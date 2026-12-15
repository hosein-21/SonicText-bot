# bot.py
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.environ["BOT_TOKEN"]
OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
ADMIN_ID = int(os.environ["ADMIN_ID"])  # آیدی عددی تلگرام ادمین
DB_PATH = os.getenv("DB_PATH", "bot.db")

PLAN_CREDITS = 150
PLAN_DAYS = 30
PLAN_PRICE = "۲۵۰٬۰۰۰ تومان"

CARD_NUMBER = "6277601150100392"
CARD_OWNER = "حسین حسینی"
BANK_NAME = "پست‌بانک"
SUPPORT = "@BotArchitect_d"

LANGUAGES = {
    "en": "انگلیسی",
    "fa": "فارسی",
    "ar": "عربی",
    "tr": "ترکی",
    "fr": "فرانسوی",
    "de": "آلمانی",
    "es": "اسپانیایی",
    "ru": "روسی",
    "zh": "چینی",
    "hi": "هندی",
}

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_TTS_URL = "https://api.openai.com/v1/audio/speech"


def now_utc():
    return datetime.now(timezone.utc)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                language TEXT NOT NULL DEFAULT 'en',
                credits INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT
            )
        """)


def ensure_user(user_id: int):
    with db() as con:
        con.execute(
            "INSERT OR IGNORE INTO users(user_id) VALUES (?)",
            (user_id,),
        )


def get_user(user_id: int):
    ensure_user(user_id)
    with db() as con:
        return con.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()


def is_subscription_active(user) -> bool:
    if not user["expires_at"]:
        return False
    return datetime.fromisoformat(user["expires_at"]) > now_utc()


def consume_credit(user_id: int) -> bool:
    """اعتبار را اتمیک کم می‌کند تا اعتبار منفی نشود."""
    with db() as con:
        row = con.execute(
            "SELECT credits, expires_at FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()

        if not row or row["credits"] <= 0 or not row["expires_at"]:
            return False

        if datetime.fromisoformat(row["expires_at"]) <= now_utc():
            return False

        cur = con.execute(
            """UPDATE users SET credits = credits - 1
               WHERE user_id = ? AND credits > 0""",
            (user_id,),
        )
        return cur.rowcount == 1


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ensure_user(update.effective_user.id)
    await update.message.reply_text(
        "سلام! متن را بفرستید تا به زبان انتخابی‌تان ترجمه و به صدا تبدیل شود.\n\n"
        "/language انتخاب زبان\n"
        "/account مشاهده اعتبار و اشتراک\n"
        "/buy خرید اشتراک"
    )


async def choose_language(update: Update, context: ContextTypes.DEFAULT_TYPE):
    buttons = [
        InlineKeyboardButton(name, callback_data=f"lang:{code}")
        for code, name in LANGUAGES.items()
    ]
    keyboard = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    await update.message.reply_text(
        "زبان مقصد را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def language_selected(
    update: Update, context: ContextTypes.DEFAULT_TYPE
):
    query = update.callback_query
    await query.answer()

    code = query.data.split(":", 1)[1]
    if code not in LANGUAGES:
        await query.edit_message_text("زبان انتخاب‌شده معتبر نیست.")
        return

    ensure_user(query.from_user.id)
    with db() as con:
        con.execute(
            "UPDATE users SET language = ? WHERE user_id = ?",
            (code, query.from_user.id),
        )

    await query.edit_message_text(
        f"زبان مقصد روی «{LANGUAGES[code]}» تنظیم شد."
    )


async def account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    if is_subscription_active(user):
        expiry = datetime.fromisoformat(user["expires_at"]).strftime("%Y-%m-%d")
        message = (
            f"اعتبار باقی‌مانده: {user['credits']}\n"
            f"اعتبار تا تاریخ {expiry} معتبر است.\n"
            f"زبان مقصد: {LANGUAGES.get(user['language'], 'انگلیسی')}"
        )
    else:
        message = (
            "اشتراک فعالی ندارید یا اشتراک شما منقضی شده است.\n"
            "برای خرید اشتراک /buy را بزنید."
        )
    await update.message.reply_text(message)


async def buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"اشتراک یک‌ماهه: {PLAN_CREDITS} اعتبار — {PLAN_PRICE}\n\n"
        f"شماره کارت: {CARD_NUMBER}\n"
        f"به نام: {CARD_OWNER}\n"
        f"بانک: {BANK_NAME}\n\n"
        "پس از کارت‌به‌کارت، تصویر رسید و آیدی عددی تلگرام خود را "
        f"برای ادمین بفرستید: {SUPPORT}\n"
        "پس از بررسی رسید، ادمین اشتراک را فعال می‌کند."
    )


async def translate_text(text: str, language: str) -> str:
    language_name = LANGUAGES[language]

    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            OPENAI_CHAT_URL,
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            json={
                "model": "gpt-4o-mini",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"Translate the user's text into {language_name}. "
                            "Return only the translation, with no explanation."
                        ),
                    },
                    {"role": "user", "content": text},
                ],
            },
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()


async def text_to_speech(text: str) -> bytes:
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(
            OPENAI_TTS_URL,
            headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
            json={
                "model": "gpt-4o-mini-tts",
                "voice": "alloy",
                "input": text,
                "response_format": "opus",
            },
        )
        response.raise_for_status()
        return response.content


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user = get_user(user_id)

    if not is_subscription_active(user) or user["credits"] <= 0:
        await update.message.reply_text(
            "اعتبار کافی یا اشتراک فعال ندارید )
        return

    text = update.message.text.strip()
    if not text:
        return
    if len(text) > 3000:
        await update.message.reply_text("حداکثر طول متن ۳۰۰۰ کاراکتر است.")
        return

    await update.message.reply_text("در حال ترجمه و ساخت صدا…")

    try:
        translated = await translate_text(text, user["language"])
        audio = await text_to_speech(translated)
    except Exception:
        await update.message.reply_text(
            "در پردازش متن خطایی رخ داد. لطفاً دوباره تلاش کنید."
        )
        return

    # اعتبار فقط پس از موفقیت ترجمه و ساخت صدا کم می‌شود.
    if not consume_credit(user_id):
        await update.message.reply_text(
            "اعتبار شما تمام شده یا اشتراک منقضی شده است. برای خرید /buy را بزنید."
        )
        return

    await update.message.reply_text(
        f"ترجمه به {LANGUAGES[user['language']]}:\n{translated}"
    )
    await update.message.reply_voice(voice=audio)


async def approve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("شما اجازه اجرای این دستور را ندارید.")
        return

    try:
        user_id = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("روش استفاده: /approve آیدی_عددی_کاربر")
        return

    ensure_user(user_id)
    user = get_user(user_id)

    current_expiry = user["expires_at"]
    base = now_utc()

    if current_expiry:
        old_expiry = datetime.fromisoformat(current_expiry)
        if old_expiry > base:
            base = old_expiry

    new_expiry = base + timedelta(days=PLAN_DAYS)

    with db() as con:
        con.execute(
            "UPDATE users SET credits = credits + ?, expires_at = ? WHERE user_id = ?",
            (PLAN_CREDITS, new_expiry.isoformat(), user_id),
        )

    await update.message.reply_text(
        f"اشتراک کاربر {user_id} فعال شد: "
        f"{PLAN_CREDITS} اعتبار، تا {new_expiry:%Y-%m-%d}."
    )

    try:
        await context.bot.send_message(
            user_id,
            f"پرداخت شما تأیید شد و {PLAN_CREDITS} اعتبار به حسابتان اضافه شد.",
        )
    except Exception:
        pass


def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("language", choose_language))
    app.add_handler(CommandHandler("account", account))
    app.add_handler(CommandHandler("buy", buy))
    app.add_handler(CommandHandler("approve", approve))
    app.add_handler(CallbackQueryHandler(language_selected, pattern=r"^lang:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling()


if __name__ == "__main__":
    main()