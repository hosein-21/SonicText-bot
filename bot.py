# -*- coding: utf-8 -*-
"""
ربات دوستمن: ترجمه + تبدیل متن به صدا با اشتراک (کارت به کارت)

نصب:
    pip install "python-telegram-bot>=20" requests deep-translator

اجرا:
    export BOT_TOKEN="توکن ربات"
    export ADMIN_ID="آیدی عددی تلگرام شما"   # از @userinfobot بگیرید
    export FISH_API_KEY="کلید Fish.audio"
    export FISH_VOICE_ID="آیدی صدای کلون‌شده"
    python dosteman_bot.py
"""
import asyncio
import io
import logging
import math
import os
import re
import sqlite3
import time

import requests
from deep_translator import GoogleTranslator
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(level=logging.INFO)
load_dotenv()

# ───────────── تنظیمات ─────────────
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
FISH_API_KEY = os.getenv("FISH_API_KEY", "")
FISH_VOICE_ID = os.getenv("FISH_VOICE_ID", "")
FISH_MODEL = "s2.1-pro"  # مدل پولی با قیمت مشخص؛ برای تست رایگان: s2.1-pro-free

CARD_NUMBER = "6277601150100392"
CARD_OWNER = "حسین حسینی"
CARD_BANK = "پست بانک"
SUPPORT_ID = "@BotArchitect_d"

FREE_USES = 1            # تعداد دفعات رایگان برای هر کاربر (یک جمله تست)
FREE_MAX_CHARS = 150     # سقف طول «یک جمله» در پلن رایگان
CHARS_PER_CREDIT = 100   # هر ۱ اعتبار = چند کاراکتر (خودتان تغییر دهید)
MAX_CHARS = 1000         # حداکثر طول هر متن

PLANS = {
    "m1": {"title": "اشتراک یک‌ماهه", "credits": 150, "price": 250_000, "days": 30},
    # برای افزودن پلن‌های ۳ ماهه و ۱۲ ماهه، همین‌جا اضافه کنید.
}

LANGS = {
    "en": "🇬🇧 انگلیسی", "ar": "🇸🇦 عربی", "tr": "🇹🇷 ترکی",
    "fr": "🇫🇷 فرانسوی", "de": "🇩🇪 آلمانی", "es": "🇪🇸 اسپانیایی",
    "ru": "🇷🇺 روسی", "zh-CN": "🇨🇳 چینی", "hi": "🇮🇳 هندی", "it": "🇮🇹 ایتالیایی",
}

# ───────────── دیتابیس ─────────────
db = sqlite3.connect("bot.db", check_same_thread=False)
db.executescript(
    """
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    credits INTEGER DEFAULT 0,
    expires INTEGER DEFAULT 0,
    free_left INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS payments(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    plan TEXT,
    status TEXT DEFAULT 'pending',
    created INTEGER
);
"""
)
db.commit()


def get_user(uid: int):
    row = db.execute("SELECT credits, expires, free_left FROM users WHERE user_id=?", (uid,)).fetchone()
    if not row:
        db.execute("INSERT INTO users(user_id, free_left) VALUES(?,?)", (uid, FREE_USES))
        db.commit()
        row = (0, 0, FREE_USES)
    credits, expires, free_left = row
    if expires < time.time():
        credits = 0  # اشتراک منقضی شده
    return {"credits": credits, "expires": expires, "free_left": free_left}


def fmt_date(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def is_one_sentence(text: str) -> bool:
    """متن رایگان فقط باید یک جمله و کوتاه باشد."""
    if len(text) > FREE_MAX_CHARS:
        return False
    parts = [p for p in re.split(r"[.!?؟…\n]+", text) if p.strip()]
    return len(parts) <= 1


# ───────────── ترجمه و صدا ─────────────
def translate_sync(text: str, lang: str) -> str:
    return GoogleTranslator(source="auto", target=lang).translate(text)


def tts_sync(text: str) -> bytes:
    # مستندات Fish.audio را برای نسخه‌ی API چک کنید؛ ساختار ممکن است تغییر کند.
    r = requests.post(
        "https://api.fish.audio/v1/tts",
        headers={"Authorization": f"Bearer {FISH_API_KEY}", "model": FISH_MODEL},
        json={"text": text, "reference_id": FISH_VOICE_ID, "format": "mp3"},
        timeout=120,
    )
    r.raise_for_status()
    return r.content


# ───────────── دستورات کاربر ─────────────
def main_menu():
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("💎 خرید اشتراک", callback_data="plans")],
            [InlineKeyboardButton("👤 حساب من", callback_data="me")],
        ]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    get_user(update.effective_user.id)
    await update.message.reply_text(
        "🎙 Sonic Text | ربات ترجمه و تبدیل متن به صدا\n\n"
        "متنتون رو بفرستید، زبان مقصد رو انتخاب کنید و فایل صوتی آماده رو بگیرید.\n\n"
        "🌍 ۱۰ زبان: انگلیسی، عربی، ترکی، فرانسوی، آلمانی، اسپانیایی، فارسی، چینی، هندی، ایتالیایی\n"
        "🎁 تست رایگان با ۱۰۰ کارکتر\n"
        "💎 اشتراک ماهانه: ۲۵۰,۰۰۰ تومان\n\n"
        f"📩 پشتیبانی: {SUPPORT_ID}",
        reply_markup=main_menu(),
    )


async def show_plans(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    rows = [
        [InlineKeyboardButton(f"{p['title']} | {p['credits']} اعتبار | {p['price']:,} تومان", callback_data=f"buy:{k}")]
        for k, p in PLANS.items()
    ]
    await q.message.reply_text("یکی از پلن‌ها را انتخاب کنید:", reply_markup=InlineKeyboardMarkup(rows))


async def show_me(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    u = get_user(q.from_user.id)
    msg = f"🎁 استفاده‌ی رایگان باقی‌مانده: {u['free_left']}\n💰 اعتبار: {u['credits']}"
    if u["credits"] > 0:
        msg += f"\n📅 انقضا: {fmt_date(u['expires'])}"
    await q.message.reply_text(msg)


async def buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    plan_key = q.data.split(":")[1]
    plan = PLANS.get(plan_key)
    if not plan:
        return
    cur = db.execute(
        "INSERT INTO payments(user_id, plan, created) VALUES(?,?,?)",
        (q.from_user.id, plan_key, int(time.time())),
    )
    db.commit()
    context.user_data["receipt_for"] = cur.lastrowid
    await q.message.reply_text(
        f"🧾 {plan['title']} ({plan['credits']} اعتبار)\n"
        f"مبلغ: {plan['price']:,} تومان\n\n"
        f"💳 شماره کارت:\n{CARD_NUMBER}\n"
        f"به نام: {CARD_OWNER}\n"
        f"بانک: {CARD_BANK}\n\n"
        "بعد از واریز، «عکس رسید» را همین‌جا بفرستید تا بعد از تأیید، اشتراک شما فعال شود."
    )


async def receipt(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pid = context.user_data.get("receipt_for")
    if not pid:
        await update.message.reply_text("اول از منوی «خرید اشتراک» یک پلن انتخاب کنید.")
        return
    row = db.execute("SELECT plan, status FROM payments WHERE id=?", (pid,)).fetchone()
    if not row or row[1] != "pending":
        await update.message.reply_text("این سفارش دیگر فعال نیست. دوباره پلن را انتخاب کنید.")
        return
    user = update.effective_user
    plan = PLANS[row[0]]
    kb = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ تأیید", callback_data=f"ok:{pid}"),
            InlineKeyboardButton("❌ رد", callback_data=f"no:{pid}"),
        ]]
    )
    caption = (
        f"سفارش #{pid}\nکاربر: {user.full_name} (@{user.username})\nآیدی: {user.id}\n"
        f"پلن: {plan['title']} | {plan['price']:,} تومان"
    )
    await context.bot.send_photo(ADMIN_ID, update.message.photo[-1].file_id, caption=caption, reply_markup=kb)
    context.user_data.pop("receipt_for", None)
    await update.message.reply_text("✅ رسید ارسال شد. بعد از بررسی، نتیجه به شما اعلام می‌شود.")


async def admin_decision(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q.from_user.id != ADMIN_ID:
        await q.answer("اجازه ندارید.", show_alert=True)
        return
    await q.answer()
    action, pid = q.data.split(":")
    row = db.execute("SELECT user_id, plan, status FROM payments WHERE id=?", (int(pid),)).fetchone()
    if not row or row[2] != "pending":
        await q.edit_message_caption("این سفارش قبلاً بررسی شده است.")
        return
    uid, plan_key, _ = row
    plan = PLANS[plan_key]
    if action == "ok":
        u = get_user(uid)
        start_ts = max(int(time.time()), u["expires"])
        new_exp = start_ts + plan["days"] * 86400
        new_credits = u["credits"] + plan["credits"]
        db.execute("UPDATE users SET credits=?, expires=? WHERE user_id=?", (new_credits, new_exp, uid))
        db.execute("UPDATE payments SET status='approved' WHERE id=?", (int(pid),))
        db.commit()
        await context.bot.send_message(
            uid, f"🎉 پرداخت تأیید شد.\n💰 اعتبار: {new_credits}\n📅 انقضا: {fmt_date(new_exp)}"
        )
        await q.edit_message_caption(q.message.caption + "\n\n✅ تأیید شد")
    else:
        db.execute("UPDATE payments SET status='rejected' WHERE id=?", (int(pid),))
        db.commit()
        await context.bot.send_message(uid, f"❌ پرداخت تأیید نشد. در صورت اشتباه با {SUPPORT_ID} در تماس باشید.")
        await q.edit_message_caption(q.message.caption + "\n\n❌ رد شد")


# ───────────── تولید صدا ─────────────
async def got_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if len(text) > MAX_CHARS:
        await update.message.reply_text(f"متن خیلی طولانی است (حداکثر {MAX_CHARS} کاراکتر).")
        return
    context.user_data["text"] = text
    rows, row = [], []
    for code, name in LANGS.items():
        row.append(InlineKeyboardButton(name, callback_data=f"lang:{code}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    await update.message.reply_text("زبان مقصد را انتخاب کنید:", reply_markup=InlineKeyboardMarkup(rows))


async def choose_lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    text = context.user_data.get("text")
    if not text:
        await q.message.reply_text("اول متن را بفرستید.")
        return
    lang = q.data.split(":", 1)[1]
    uid = q.from_user.id
    u = get_user(uid)
    cost = math.ceil(len(text) / CHARS_PER_CREDIT)

    use_free = False
    if u["credits"] >= cost:
        pass
    elif u["free_left"] > 0:
        if not is_one_sentence(text):
            await q.message.reply_text(
                f"🎁 استفاده‌ی رایگان فقط برای «یک جمله» (حداکثر {FREE_MAX_CHARS} کاراکتر) است.\n"
                "برای متن بلندتر اشتراک تهیه کنید.",
                reply_markup=main_menu(),
            )
            return
        use_free = True
    else:
        await q.message.reply_text("اعتبار شما کافی نیست. از منوی «خرید اشتراک» اقدام کنید.", reply_markup=main_menu())
        return

    wait = await q.message.reply_text("⏳ در حال ترجمه و ساخت صدا...")
    try:
        translated = await asyncio.to_thread(translate_sync, text, lang)
        audio = await asyncio.to_thread(tts_sync, translated)
    except Exception:
        logging.exception("generation failed")
        await wait.edit_text("خطا در ساخت صدا. اعتبار شما کم نشد، دوباره تلاش کنید.")
        return

    if use_free:
        db.execute("UPDATE users SET free_left=free_left-1 WHERE user_id=?", (uid,))
    else:
        db.execute("UPDATE users SET credits=credits-? WHERE user_id=?", (cost, uid))
    db.commit()

    bio = io.BytesIO(audio)
    bio.name = "voice.mp3"
    await q.message.reply_audio(bio, caption=translated[:1000])
    await wait.delete()
    context.user_data.pop("text", None)
    if use_free:
        await q.message.reply_text(
            "✅ تست رایگان شما تمام شد.\n"
            "برای ادامه و ترجمه‌ی متن‌های بلندتر، اشتراک تهیه کنید 👇",
            reply_markup=main_menu(),
        )


# ───────────── دستور ادمین ─────────────
async def add_credit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/add USER_ID CREDITS DAYS  — شارژ دستی"""
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        uid, credits, days = map(int, context.args)
    except ValueError:
        await update.message.reply_text("فرمت: /add USER_ID CREDITS DAYS")
        return
    u = get_user(uid)
    exp = max(int(time.time()), u["expires"]) + days * 86400
    db.execute("UPDATE users SET credits=?, expires=? WHERE user_id=?", (u["credits"] + credits, exp, uid))
    db.commit()
    await update.message.reply_text("انجام شد ✅")


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/stats — آمار فروش و کاربران (فقط ادمین)"""
    if update.effective_user.id != ADMIN_ID:
        return
    now = int(time.time())
    total_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    active = db.execute("SELECT COUNT(*) FROM users WHERE expires>? AND credits>0", (now,)).fetchone()[0]
    approved = db.execute("SELECT plan, COUNT(*) FROM payments WHERE status='approved' GROUP BY plan").fetchall()
    pending = db.execute("SELECT COUNT(*) FROM payments WHERE status='pending'").fetchone()[0]
    income = sum(PLANS[p]["price"] * c for p, c in approved if p in PLANS)
    month_start = now - 30 * 86400
    month_rows = db.execute(
        "SELECT plan, COUNT(*) FROM payments WHERE status='approved' AND created>? GROUP BY plan", (month_start,)
    ).fetchall()
    month_income = sum(PLANS[p]["price"] * c for p, c in month_rows if p in PLANS)
    await update.message.reply_text(
        "📊 آمار ربات\n"
        f"👥 کل کاربران: {total_users}\n"
        f"✅ اشتراک فعال: {active}\n"
        f"🕓 سفارش در انتظار: {pending}\n"
        f"🛒 فروش موفق: {sum(c for _, c in approved)}\n"
        f"💵 کل درآمد: {income:,} تومان\n"
        f"📅 درآمد ۳۰ روز اخیر: {month_income:,} تومان"
    )


async def active_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/users — لیست مشتری‌های دارای اشتراک فعال (فقط ادمین)"""
    if update.effective_user.id != ADMIN_ID:
        return
    rows = db.execute(
        "SELECT user_id, credits, expires FROM users WHERE expires>? AND credits>0 ORDER BY expires",
        (int(time.time()),),
    ).fetchall()
    if not rows:
        await update.message.reply_text("فعلاً مشتری فعالی نیست.")
        return
    lines = [f"{uid} | اعتبار: {c} | انقضا: {fmt_date(e)}" for uid, c, e in rows[:50]]
    await update.message.reply_text("👥 مشتری‌های فعال:\n" + "\n".join(lines))


def main():
    required = {
        "BOT_TOKEN": BOT_TOKEN,
        "FISH_API_KEY": FISH_API_KEY,
        "FISH_VOICE_ID": FISH_VOICE_ID,
    }
    missing = [name for name, value in required.items() if not value]
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است.")
    if missing:
        raise RuntimeError("متغیرهای محیطی تنظیم‌نشده: " + ", ".join(missing))
    if ADMIN_ID == 0:
        raise RuntimeError("ADMIN_ID تنظیم نشده است.")
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("users", active_users))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("add", add_credit))
    app.add_handler(CallbackQueryHandler(show_plans, pattern="^plans$"))
    app.add_handler(CallbackQueryHandler(show_me, pattern="^me$"))
    app.add_handler(CallbackQueryHandler(buy, pattern="^buy:"))
    app.add_handler(CallbackQueryHandler(admin_decision, pattern="^(ok|no):"))
    app.add_handler(CallbackQueryHandler(choose_lang, pattern="^lang:"))
    app.add_handler(MessageHandler(filters.PHOTO, receipt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, got_text))
    app.run_polling()


if __name__ == "__main__":
    main()
