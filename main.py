import os
import json
import asyncio
import logging
import threading

from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

from groq import Groq
from supabase import create_client, Client

# =========================
# CONFIG
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

ADMIN_ID = 8287002826

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

# =========================
# SUPABASE
# =========================

supabase: Client = create_client(
    SUPABASE_URL,
    SUPABASE_KEY
)

# =========================
# HEALTH CHECK
# =========================

class HealthHandler(BaseHTTPRequestHandler):

    def do_GET(self):

        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.end_headers()

        self.wfile.write(json.dumps({
            "status": "online",
            "bot": "MOJO AI"
        }).encode())

def run_health_server():

    port = int(os.environ.get("PORT", 8080))

    server = HTTPServer(
        ("0.0.0.0", port),
        HealthHandler
    )

    logging.info(f"Health server running on {port}")

    server.serve_forever()

# =========================
# CHAT HISTORY
# =========================

def get_history(user_id):

    try:

        response = supabase.table("history") \
            .select("chat_history") \
            .eq("user_id", str(user_id)) \
            .execute()

        if response.data:
            return json.loads(
                response.data[0]["chat_history"]
            )

        return []

    except Exception as e:

        logging.error(f"History Load Error: {e}")

        return []

def save_history(user_id, history):

    try:

        history = history[-10:]

        supabase.table("history").upsert({
            "user_id": str(user_id),
            "chat_history": json.dumps(history)
        }).execute()

    except Exception as e:

        logging.error(f"History Save Error: {e}")

# =========================
# LONG TERM MEMORY
# =========================

def save_memory(user_id, memory):

    try:

        supabase.table("memories").insert({
            "user_id": str(user_id),
            "memory": memory
        }).execute()

    except Exception as e:

        logging.error(f"Memory Save Error: {e}")

def get_memories(user_id):

    try:

        response = supabase.table("memories") \
            .select("memory") \
            .eq("user_id", str(user_id)) \
            .execute()

        if response.data:
            return [m["memory"] for m in response.data]

        return []

    except Exception as e:

        logging.error(f"Memory Load Error: {e}")

        return []

# =========================
# API SYSTEM
# =========================

current_api_index = 0

def get_all_apis():

    try:

        response = supabase.table("api_keys") \
            .select("*") \
            .eq("status", "active") \
            .execute()

        return response.data

    except Exception as e:

        logging.error(f"API Load Error: {e}")

        return []

def get_client():

    global current_api_index

    apis = get_all_apis()

    if not apis:
        return None

    api_key = apis[current_api_index]["api_key"]

    return Groq(api_key=api_key)

def rotate_api():

    global current_api_index

    apis = get_all_apis()

    current_api_index += 1

    if current_api_index >= len(apis):
        current_api_index = 0

    logging.info(f"Switched API -> {current_api_index}")

# =========================
# SYSTEM PROMPT
# =========================

SYSTEM_PROMPT = """
You are MOJO AI.

- Smart
- Friendly
- Human-like
- Speak Bangla & English
- Use memories naturally
"""

# =========================
# MEMORY EXTRACTION
# =========================

async def extract_memory(user_text):

    try:

        client = get_client()

        loop = asyncio.get_running_loop()

        completion = await loop.run_in_executor(
            None,
            lambda: client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {
                        "role": "system",
                        "content": """
Extract important long-term memory.

If nothing important:
return ONLY NONE
"""
                    },
                    {
                        "role": "user",
                        "content": user_text
                    }
                ],
                temperature=0
            )
        )

        return completion.choices[0] \
            .message.content.strip()

    except:

        return "NONE"

# =========================
# AI CHAT
# =========================

async def ask_ai(user_id, user_text):

    global current_api_index

    try:

        client = get_client()

        history = get_history(user_id)

        memories = get_memories(user_id)

        memory_text = "\n".join(memories)

        messages = [
            {
                "role": "system",
                "content":
                SYSTEM_PROMPT +
                f"\n\nMemories:\n{memory_text}"
            }
        ]

        messages.extend(history)

        messages.append({
            "role": "user",
            "content": user_text
        })

        loop = asyncio.get_running_loop()

        completion = await loop.run_in_executor(
            None,
            lambda: client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=messages,
                temperature=0.7
            )
        )

        reply = completion.choices[0] \
            .message.content

        history.append({
            "role": "user",
            "content": user_text
        })

        history.append({
            "role": "assistant",
            "content": reply
        })

        save_history(user_id, history)

        return reply

    except Exception as e:

        error_text = str(e).lower()

        if "rate limit" in error_text \
        or "quota" in error_text:

            rotate_api()

            return await ask_ai(
                user_id,
                user_text
            )

        logging.error(f"AI Error: {e}")

        return "⚠️ AI Busy"

# =========================
# START
# =========================

async def start(update: Update,
context: ContextTypes.DEFAULT_TYPE):

    keyboard = ReplyKeyboardMarkup(
        [
            ["🤖 Bot Info"]
        ],
        resize_keyboard=True
    )

    text = """
✨ MOJO AI ONLINE ✨

Advanced AI Assistant
"""

    await update.message.reply_text(
        text,
        reply_markup=keyboard
    )

# =========================
# API ADMIN COMMANDS
# =========================

async def add_api(update: Update,
context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    try:

        new_api = context.args[0]

        supabase.table("api_keys").insert({
            "api_key": new_api,
            "status": "active"
        }).execute()

        await update.message.reply_text(
            "✅ API Added"
        )

    except:

        await update.message.reply_text(
            "/addapi API_KEY"
        )

async def list_api(update: Update,
context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    response = supabase.table(
        "api_keys"
    ).select("*").execute()

    text = "🔑 API LIST\n\n"

    for api in response.data:

        text += (
            f"ID: {api['id']}\n"
            f"Status: {api['status']}\n"
            f"{api['api_key'][:15]}...\n\n"
        )

    await update.message.reply_text(text)

async def delete_api(update: Update,
context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    try:

        api_id = int(context.args[0])

        supabase.table("api_keys") \
            .delete() \
            .eq("id", api_id) \
            .execute()

        await update.message.reply_text(
            "🗑️ API Deleted"
        )

    except:

        await update.message.reply_text(
            "/delapi API_ID"
        )

# =========================
# HANDLE MESSAGE
# =========================

async def handle_message(update: Update,
context: ContextTypes.DEFAULT_TYPE):

    user_text = update.message.text
    user_id = update.effective_user.id

    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id,
        action="typing"
    )

    memory = await extract_memory(user_text)

    if memory != "NONE":
        save_memory(user_id, memory)

    reply = await ask_ai(user_id, user_text)

    await update.message.reply_text(reply)

# =========================
# MAIN
# =========================

async def main():

    app = ApplicationBuilder() \
        .token(BOT_TOKEN) \
        .build()

    app.add_handler(
        CommandHandler("start", start)
    )

    app.add_handler(
        CommandHandler("addapi", add_api)
    )

    app.add_handler(
        CommandHandler("listapi", list_api)
    )

    app.add_handler(
        CommandHandler("delapi", delete_api)
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT &
            ~filters.COMMAND,
            handle_message
        )
    )

    async with app:

        await app.initialize()

        await app.start()

        await app.updater.start_polling(
            drop_pending_updates=True
        )

        await asyncio.Event().wait()

# =========================
# RUN
# =========================

if __name__ == "__main__":

    threading.Thread(
        target=run_health_server,
        daemon=True
    ).start()

    asyncio.run(main())
