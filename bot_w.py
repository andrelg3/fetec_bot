import os
import asyncio
import sqlite3
import requests
from pathlib import Path
from dotenv import load_dotenv
from aiohttp import web
from groq import Groq

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=BASE_DIR / '.env')

# Credenciais
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
WA_INSTANCE_ID = os.getenv("WA_INSTANCE_ID")  # ID da instância do gateway
WA_TOKEN = os.getenv("WA_TOKEN")              # Token do gateway

groq_client = Groq(api_key=GROQ_API_KEY)
MODELO_IA = "llama-3.3-70b-versatile"
DB_PATH = BASE_DIR / 'tutor_memoria.db'
EDITAL_PATH = BASE_DIR / 'conteudo_editais.txt'

def carregar_base_conhecimento():
    if EDITAL_PATH.exists():
        try:
            conteudo = EDITAL_PATH.read_text(encoding='utf-8', errors='ignore').strip()
            if conteudo:
                return conteudo[:15000]
        except Exception as e:
            print(f"❌ Erro ao ler edital: {e}")
    return "Diretrizes gerais da FETECMS."

def obter_instrucao_sistema():
    base_texto = carregar_base_conhecimento()
    return (
        "Você é o Consultor Inteligente da FETECMS no WhatsApp.\n"
        "Sua missão é ajudar com dúvidas sobre as regras e prazos da feira.\n\n"
        "REGRAS:\n"
        "1. Responda de forma gentil, direta e curta (evite textos longos para o WhatsApp).\n"
        "2. Baseie suas respostas estritamente no texto fornecido abaixo.\n"
        "3. Não use formatações complexas, apenas *negrito* se necessário.\n\n"
        f"=== CONTEÚDO DO EDITAL ===\n{base_texto}"
    )

# Banco de Dados (Mantido estilo Jarvis)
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
        cursor.execute("DELETE FROM historico WHERE id NOT IN (SELECT id FROM historico WHERE user_id = ? ORDER BY id DESC LIMIT 6) AND user_id = ?", (str(user_id), str(user_id)))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"❌ Erro banco: {e}")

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

# Função para enviar mensagem de volta para o WhatsApp
def enviar_mensagem_whatsapp(chat_id, texto):
    # Exemplo utilizando formato padrão de Gateways HTTP (Z-API, Z-PRO, etc)
    url = f"https://api.z-api.io/instances/{WA_INSTANCE_ID}/token/{WA_TOKEN}/send-text"
    payload = {"phone": chat_id, "message": texto}
    try:
        response = requests.post(url, json=payload, timeout=10)
        return response.status_code == 200
    except Exception as e:
        print(f"❌ Erro ao enviar WA: {e}")
        return False

# Receptor do Webhook (Substitui o polling do Telegram)
async def handle_webhook(request):
    try:
        data = await request.json()
        
        # Filtra para checar se é uma mensagem recebida (padrão da maioria dos gateways)
        if "text" in data and "phone" in data:
            texto_usuario = data["text"]["message"]
            chat_id = data["phone"]
            
            # Evita responder a si mesmo
            if data.get("fromMe", False):
                return web.Response(text="OK")
                
            salvar_no_historico(chat_id, "user", texto_usuario)
            contexto_conversa = obter_historico(chat_id)
            
            instrucao_sistema = obter_instrucao_sistema()
            mensagens_api = [{"role": "system", "content": instrucao_sistema}] + contexto_conversa
            
            completion = groq_client.chat.completions.create(
                model=MODELO_IA,
                messages=mensagens_api,
                temperature=0.3
            )
            resposta_ia = completion.choices[0].message.content
            
            salvar_no_historico(chat_id, "assistant", resposta_ia)
            enviar_mensagem_whatsapp(chat_id, resposta_ia)
            
        return web.Response(text="Processed")
    except Exception as e:
        print(f"💥 Erro no Webhook: {e}")
        return web.Response(text="Error", status=500)

async def handle_ping(request):
    return web.Response(text="Jarvis FETEC WhatsApp Online!")

async def main():
    inicializar_banco()
    
    web_app = web.Application()
    web_app.router.add_get('/', handle_ping)
    web_app.router.add_post('/webhook', handle_webhook) # Rota que vai receber as mensagens do Whats
    
    porta = int(os.environ.get("PORT", 5000))
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, '0.0.0.0', porta)
    await site.start()
    print(f"🌐 Servidor Web WhatsApp rodando na porta {porta}")
    
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        await runner.cleanup()

if __name__ == '__main__':
    asyncio.run(main())
