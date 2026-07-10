import os
import asyncio
import sqlite3
from pathlib import Path
from dotenv import load_dotenv

from aiohttp import web
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes
from groq import Groq

# Configurações de Pastas e Ambiente
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=BASE_DIR / '.env')

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

groq_client = Groq(api_key=GROQ_API_KEY)
MODELO_IA = "llama-3.1-8b-instant"
DB_PATH = BASE_DIR / 'tutor_memoria.db'
EDITAL_PATH = BASE_DIR / 'conteudo_editais.txt'

# 1. Carrega o texto extraído dos PDFs
def carregar_base_conhecimento():
    if EDITAL_PATH.exists():
        try:
            conteudo = EDITAL_PATH.read_text(encoding='utf-8', errors='ignore').strip()
            if conteudo:
                return conteudo
        except Exception as e:
            print(f"❌ Erro ao ler o arquivo de texto: {e}")
    return "Diretrizes gerais da FETECMS."

def obter_instrucao_sistema():
    base_texto = carregar_base_conhecimento()
    return (
        "Você é o Consultor Inteligente da FETECMS (Feira de Tecnologias, Engenharias e Ciências de MS).\n"
        "Sua missão é ajudar alunos e orientadores com dúvidas sobre as regras e prazos da feira.\n\n"
        "REGRAS DIRETAS:\n"
        "1. Responda de forma gentil, prestativa e sempre em Português Brasileiro.\n"
        "2. Baseie suas respostas estritamente no texto fornecido abaixo.\n"
        "3. Se a informação não estiver no texto, diga educadamente que não encontrou no edital atual e oriente a contatar a organização. Não invente regras.\n"
        "4. Use Markdown para destacar pontos importantes (listas, negritos).\n\n"
        f"=== CONTEÚDO DO EDITAL ===\n{base_texto}"
    )

# 2. Banco de Dados para Memória de Contexto (Estilo Jarvis)
def inicializar_banco():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS historico (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            role TEXT,
            content TEXT
        )
    """)
    conn.commit()
    conn.close()

def salvar_no_historico(user_id, role, content):
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("INSERT INTO historico (user_id, role, content) VALUES (?, ?, ?)", (str(user_id), role, content))
        conn.commit()
        # Mantém apenas as últimas 10 mensagens para não sobrecarregar o prompt
        cursor.execute("""
            DELETE FROM historico 
            WHERE id NOT IN (SELECT id FROM historico WHERE user_id = ? ORDER BY id DESC LIMIT 10)
            AND user_id = ?
        """, (str(user_id), str(user_id)))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"❌ Erro ao salvar histórico: {e}")

def obter_historico(user_id):
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT role, content FROM historico WHERE user_id = ? ORDER BY id ASC", (str(user_id),))
        rows = cursor.fetchall()
        conn.close()
        return [{"role": row[0], "content": row[1]} for row in rows]
    except Exception as e:
        return []

# 3. Processamento das Mensagens do Telegram
async def responder_usuario(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
        
    chat_id = update.message.chat_id
    
    try:
        # Tenta ler o arquivo exatamente como o bot faz
        if EDITAL_PATH.exists():
            texto_do_edital = EDITAL_PATH.read_text(encoding='utf-8', errors='ignore').strip()
            
            if not texto_do_edital:
                resposta_teste = "⚠️ O arquivo 'conteudo_editais.txt' existe no servidor, mas está TOTALMENTE VAZIO."
            else:
                # Pega apenas as primeiras linhas para não estourar o limite de caracteres do Telegram
                trecho = texto_do_edital[:1000]
                resposta_teste = f"✅ Arquivo lido com sucesso no Render!\n\n**Total de caracteres:** {len(texto_do_edital)}\n\n**Começo do texto:**\n{trecho}"
        else:
            resposta_teste = f"❌ O arquivo 'conteudo_editais.txt' NÃO foi encontrado no servidor.\nCaminho esperado: {EDITAL_PATH}"
            
        await update.message.reply_text(resposta_teste, parse_mode="Markdown")
        
    except Exception as e:
        await update.message.reply_text(f"💥 Erro físico ao tentar ler o arquivo: {str(e)}")
        
    except Exception as e:
        print(f"❌ [Erro na execução]: {e}")
        await update.message.reply_text("Desculpe, tive um problema ao processar sua pergunta. Pode tentar de novo?")

# 4. Servidor Web Integrado (Evita erro de porta no Render)
async def handle_ping(request):
    return web.Response(text="FETEC Online!")

async def main():
    inicializar_banco()
    
    # Inicializa Bot do Telegram
    builder = Application.builder().token(TELEGRAM_TOKEN)
    app = builder.build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, responder_usuario))
    
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    print("🤖 Bot conectado ao Telegram!")
    
    # Inicializa Servidor Web na mesma thread assíncrona
    web_app = web.Application()
    web_app.router.add_get('/', handle_ping)
    
    porta = int(os.environ.get("PORT", 5000))
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', porta)
    await site.start()
    print(f"🌐 Servidor Web escutando na porta {porta}")
    
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
