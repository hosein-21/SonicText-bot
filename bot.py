# -*- coding: utf-8 -*-
"""
ربات دوستمن: ترجمه + تبدیل متن به صدا با اشتراک (کارت به کارت)

نصب:
    pip install -r requirements.txt

اجرا:
    export BOT_TOKEN="توکن ربات"
    export ADMIN_ID="آیدی عددی تلگرام شما"   # از @userinfobot بگیرید
    export FISH_API_KEY="کلید Fish.audio"
    export FISH_VOICE_ID="آیدی صدای کلون‌شده"
    python bot.py
"""
import asyncio
import io
import logging
import math
import os
import re
import sqlite3
import time
from datetime import time as datetime_time

import feedparser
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
CHANNEL_ID = os.getenv("CHANNEL_ID", "")
CHANNEL_USERNAME = os.getenv("CHANNEL_USERNAME", "")
RSS_URL = os.getenv("RSS_URL", "")
RSS_INTERVAL_MINUTES = int(os.getenv("RSS_INTERVAL_MINUTES", "360"))
RSS_AUTO_TRANSLATE_TO = os.getenv("RSS_AUTO_TRANSLATE_TO", "")
RSS_MAX_PER_RUN = int(os.getenv("RSS_MAX_PER_RUN", "3"))
AUDIO_SUB_PRICE = int(os.getenv("AUDIO_SUB_PRICE", "99000"))
AUDIO_SUB_3_MONTH_PRICE = int(os.getenv("AUDIO_SUB_3_MONTH_PRICE", "269000"))
AUDIO_SUB_YEAR_PRICE = int(os.getenv("AUDIO_SUB_YEAR_PRICE", "949000"))
ENTERPRISE_PLAN_PRICE = int(os.getenv("ENTERPRISE_PLAN_PRICE", "490000"))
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

AUDIO_SUB_PLANS = {
    "audio_sub_m1": {
        "title": "اشتراک کانال صوتی — ماهانه",
        "price": AUDIO_SUB_PRICE,
        "days": 30,
    },
    "audio_sub_m3": {
        "title": "اشتراک کانال صوتی — سه‌ماهه (حدود ۱۰٪ تخفیف)",
        "price": AUDIO_SUB_3_MONTH_PRICE,
        "days": 90,
    },
    "audio_sub_y1": {
        "title": "اشتراک کانال صوتی — سالانه (حدود ۲۰٪ تخفیف)",
        "price": AUDIO_SUB_YEAR_PRICE,
        "days": 365,
    },
}
ENTERPRISE_PLAN = {
    "title": "پلن سازمانی — راه‌اندازی ربات",
    "price": ENTERPRISE_PLAN_PRICE,
}
PAYMENT_PRICES = {
    **{key: plan["price"] for key, plan in PLANS.items()},
    **{key: plan["price"] for key, plan in AUDIO_SUB_PLANS.items()},
    "audio_sub": AUDIO_SUB_PRICE,
    "enterprise": ENTERPRISE_PLAN_PRICE,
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
CREATE TABLE IF NOT EXISTS audio_subscriptions(
    user_id INTEGER PRIMARY KEY,
    expires INTEGER DEFAULT 0,
    auto_daily INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS rss_seen(
    entry_id TEXT PRIMARY KEY,
    seen_at INTEGER
);
"""
)
db.commit()


def fetch_rss_sync():
    response = requests.get(RSS_URL, timeout=30)
    response.raise_for_status()
    return feedparser.parse(response.content)


async def rss_job(context: ContextTypes.DEFAULT_TYPE):
    """هر چند دقیقه یک‌بار فید RSS را چک می‌کند و خبرهای جدید را در کانال می‌گذارد."""
    try:
        feed = await asyncio.to_thread(fetch_rss_sync)
    except Exception:
        logging.exception("RSS fetch or parse failed")
        return

    new_count = 0
    for entry in feed.entries:
        entry_id = entry.get("id") or entry.get("link")
        if not entry_id:
            continue
        if db.execute("SELECT 1 FROM rss_seen WHERE entry_id=?", (entry_id,)).fetchone():
            continue

        title = entry.get("title", "بدون عنوان")
        summary = entry.get("summary", "")[:600]
        link = entry.get("link", "")
        text = f"📰 {title}\n\n{summary}"
        if link:
            text += f"\n\n🔗 {link}"

        if RSS_AUTO_TRANSLATE_TO:
            try:
                text = await asyncio.to_thread(translate_sync, text, RSS_AUTO_TRANSLATE_TO)
            except Exception:
                logging.exception("RSS translation failed for %s", entry_id)
                continue

        try:
            await context.bot.send_message(CHANNEL_ID, text, disable_web_page_preview=True)
            db.execute(
                "INSERT INTO rss_seen(entry_id, seen_at) VALUES(?,?)",
                (entry_id, int(time.time())),
            )
            db.commit()
            new_count += 1
        except Exception:
            logging.exception("Failed to post RSS entry %s", entry_id)

        if new_count >= RSS_MAX_PER_RUN:
            break

    if new_count:
        logging.info("RSS: %d new entries posted", new_count)


async def daily_audio_job(context: ContextTypes.DEFAULT_TYPE):
    """هر روز برای مشترکین فعال، از خبرهای تازه فایل صوتی می‌فرستد."""
    now = int(time.time())
    subs = db.execute(
        "SELECT user_id FROM audio_subscriptions WHERE expires>? AND auto_daily=1",
        (now,),
    ).fetchall()
    if not subs:
        return

    seen_ids = {
        row[0]
        for row in db.execute(
            "SELECT entry_id FROM rss_seen ORDER BY seen_at DESC LIMIT 5"
        ).fetchall()
    }
    if not seen_ids:
        return

    try:
        feed = await asyncio.to_thread(fetch_rss_sync)
    except Exception:
        logging.exception("Daily audio RSS fetch failed")
        return

    articles = []
    for entry in feed.entries:
        entry_id = entry.get("id") or entry.get("link")
        if entry_id in seen_ids:
            title = entry.get("title", "بدون عنوان")
            summary = entry.get("summary", "")[:600]
            articles.append(f"📰 {title}\n{summary}")
        if len(articles) == 5:
            break
    if not articles:
        logging.warning("Daily audio skipped: no recent RSS entries were found")
        return

    news_text = "خلاصه‌ی اخبار تازه:\n\n" + "\n\n".join(articles)
    try:
        if RSS_AUTO_TRANSLATE_TO:
            news_text = await asyncio.to_thread(
                translate_sync, news_text, RSS_AUTO_TRANSLATE_TO
            )
        audio = await asyncio.to_thread(tts_sync, news_text)
    except Exception:
        logging.exception("Daily audio generation failed")
        return

    filename = f"news_{fmt_date(now)}.mp3"
    for (uid,) in subs:
        bio = io.BytesIO(audio)
        bio.name = filename
        try:
            await context.bot.send_audio(uid, bio, caption="🎧 خلاصه‌ی خبری روز")
        except Exception:
            logging.exception("Failed to send daily audio to %s", uid)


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
    rows = [
        [InlineKeyboardButton("💎 خرید اشتراک", callback_data="plans")],
        [InlineKeyboardButton("🎧 اشتراک کانال صوتی", callback_data="audio_sub")],
        [InlineKeyboardButton("👤 حساب من", callback_data="me")],
    ]
    if CHANNEL_USERNAME:
        rows.append(
            [
                InlineKeyboardButton(
                    "📢 کانال خبری",
                    url=f"https://t.me/{CHANNEL_USERNAME.lstrip('@')}",
                )
            ]
        )
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    get_user(update.effective_user.id)
    await update.message.reply_text(
        "سلام 👋\nمتن خودتان را بفرستید، زبان مقصد را انتخاب کنید و صدای ترجمه‌شده را بگیرید.\n"
        "🎁 برای تست، یک جمله‌ی کوتاه را رایگان بفرستید.\n"
        f"پشتیبانی: {SUPPORT_ID}",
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


async def audio_sub_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    row = db.execute(
        "SELECT expires, auto_daily FROM audio_subscriptions WHERE user_id=?", (uid,)
    ).fetchone()

    active = bool(row and row[0] > time.time())
    status = f"✅ فعال تا {fmt_date(row[0])}" if active else "❌ فعال نیست"
    auto = ""
    if active:
        auto = "🔔 دریافت خودکار روزانه: روشن" if row[1] else "🔕 دریافت خودکار روزانه: خاموش"

    rows = []
    if active:
        rows.append(
            [
                InlineKeyboardButton(
                    "🔕 خاموش کردن" if row[1] else "🔔 روشن کردن",
                    callback_data="audio_toggle",
                )
            ]
        )
    for plan_key, plan in AUDIO_SUB_PLANS.items():
        rows.append(
            [
                InlineKeyboardButton(
                    f"💳 {plan['title'].split('—')[-1].strip()} "
                    f"({plan['price']:,} تومان)",
                    callback_data=f"audio_buy:{plan_key}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                f"🏢 راه‌اندازی ربات سازمانی ({ENTERPRISE_PLAN_PRICE:,} تومان/ماه)",
                callback_data="enterprise_buy",
            )
        ]
    )
    await q.message.reply_text(
        "🎧 اشتراک کانال صوتی\n\n"
        f"وضعیت: {status}\n{auto}\n\n"
        "با این اشتراک، هر روز یک فایل صوتی از مهم‌ترین خبرهای کانال "
        "به‌صورت خودکار در چت خصوصی برایتان ارسال می‌شود.\n\n"
        "برای راه‌اندازی سازمانی با RSS سفارشی و TTS اختصاصی، پلن سازمانی را انتخاب کنید.",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def audio_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    plan_key = q.data.partition(":")[2] or "audio_sub_m1"
    plan = AUDIO_SUB_PLANS.get(plan_key)
    if not plan:
        await q.edit_message_text("پلن انتخاب‌شده معتبر نیست.")
        return
    cur = db.execute(
        "INSERT INTO payments(user_id, plan, created) VALUES(?,?,?)",
        (q.from_user.id, plan_key, int(time.time())),
    )
    db.commit()
    context.user_data["receipt_for"] = cur.lastrowid
    await q.message.reply_text(
        f"🎧 {plan['title']} — {plan['price']:,} تومان\n\n"
        f"💳 شماره کارت:\n{CARD_NUMBER}\nبه نام: {CARD_OWNER}\nبانک: {CARD_BANK}\n\n"
        "بعد از واریز، عکس رسید را بفرستید."
    )


async def enterprise_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    cur = db.execute(
        "INSERT INTO payments(user_id, plan, created) VALUES(?,?,?)",
        (q.from_user.id, "enterprise", int(time.time())),
    )
    db.commit()
    context.user_data["receipt_for"] = cur.lastrowid
    await q.message.reply_text(
        f"🏢 {ENTERPRISE_PLAN['title']}\n"
        f"RSS سفارشی + صدای TTS اختصاصی — {ENTERPRISE_PLAN_PRICE:,} تومان / ماه\n\n"
        f"💳 شماره کارت:\n{CARD_NUMBER}\nبه نام: {CARD_OWNER}\nبانک: {CARD_BANK}\n\n"
        "پس از پرداخت، عکس رسید را بفرستید. پس از تأیید، برای راه‌اندازی ربات و تنظیم فید و صدا با شما هماهنگ می‌کنیم."
    )


async def audio_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    row = db.execute(
        "SELECT expires, auto_daily FROM audio_subscriptions WHERE user_id=?", (uid,)
    ).fetchone()
    if not row or row[0] <= time.time():
        await q.answer("اشتراک فعالی ندارید.", show_alert=True)
        return
    await q.answer()
    new_val = 0 if row[1] else 1
    db.execute(
        "UPDATE audio_subscriptions SET auto_daily=? WHERE user_id=?", (new_val, uid)
    )
    db.commit()
    await q.edit_message_text(
        "✅ دریافت خودکار روزانه روشن شد." if new_val else "🔕 دریافت خودکار روزانه خاموش شد."
    )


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
    if row[0] == "audio_sub":
        plan_title = AUDIO_SUB_PLANS["audio_sub_m1"]["title"]
        plan_price = AUDIO_SUB_PRICE
    elif row[0] in AUDIO_SUB_PLANS:
        audio_plan = AUDIO_SUB_PLANS[row[0]]
        plan_title = audio_plan["title"]
        plan_price = audio_plan["price"]
    elif row[0] == "enterprise":
        plan_title = ENTERPRISE_PLAN["title"]
        plan_price = ENTERPRISE_PLAN_PRICE
    else:
        plan = PLANS[row[0]]
        plan_title = f"{plan['title']} | {plan['credits']} اعتبار"
        plan_price = plan["price"]
    kb = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ تأیید", callback_data=f"ok:{pid}"),
            InlineKeyboardButton("❌ رد", callback_data=f"no:{pid}"),
        ]]
    )
    caption = (
        f"سفارش #{pid}\nکاربر: {user.full_name} (@{user.username})\nآیدی: {user.id}\n"
        f"پلن: {plan_title} | {plan_price:,} تومان"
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
    if action == "ok" and (plan_key == "audio_sub" or plan_key in AUDIO_SUB_PLANS):
        audio_plan = AUDIO_SUB_PLANS.get(
            plan_key, AUDIO_SUB_PLANS["audio_sub_m1"]
        )
        row2 = db.execute(
            "SELECT expires FROM audio_subscriptions WHERE user_id=?", (uid,)
        ).fetchone()
        base = max(int(time.time()), row2[0] if row2 else 0)
        new_exp = base + audio_plan["days"] * 86400
        db.execute(
            "INSERT INTO audio_subscriptions(user_id, expires, auto_daily) VALUES(?,?,1) "
            "ON CONFLICT(user_id) DO UPDATE SET expires=?, auto_daily=1",
            (uid, new_exp, new_exp),
        )
        db.execute("UPDATE payments SET status='approved' WHERE id=?", (int(pid),))
        db.commit()
        await context.bot.send_message(
            uid,
            f"🎧 {audio_plan['title']} فعال شد!\n📅 انقضا: {fmt_date(new_exp)}",
        )
        await q.edit_message_caption(q.message.caption + "\n\n✅ تأیید شد")
        return

    if action == "ok" and plan_key == "enterprise":
        db.execute("UPDATE payments SET status='approved' WHERE id=?", (int(pid),))
        db.commit()
        await context.bot.send_message(
            uid,
            "✅ پرداخت پلن سازمانی تأیید شد.\n"
            f"برای راه‌اندازی ربات و هماهنگی RSS و صدای اختصاصی با {SUPPORT_ID} در تماس باشید.",
        )
        await q.edit_message_caption(q.message.caption + "\n\n✅ تأیید شد")
        return

    if action == "ok":
        plan = PLANS[plan_key]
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
    income = sum(PAYMENT_PRICES.get(plan_key, 0) * count for plan_key, count in approved)
    month_start = now - 30 * 86400
    month_rows = db.execute(
        "SELECT plan, COUNT(*) FROM payments WHERE status='approved' AND created>? GROUP BY plan", (month_start,)
    ).fetchall()
    month_income = sum(
        PAYMENT_PRICES.get(plan_key, 0) * count for plan_key, count in month_rows
    )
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
    if RSS_URL and CHANNEL_ID:
        if RSS_INTERVAL_MINUTES <= 0 or RSS_MAX_PER_RUN <= 0:
            raise RuntimeError("RSS_INTERVAL_MINUTES و RSS_MAX_PER_RUN باید بزرگ‌تر از صفر باشند.")
        app.job_queue.run_repeating(
            rss_job,
            interval=RSS_INTERVAL_MINUTES * 60,
            first=0,
            name="rss",
        )
        app.job_queue.run_daily(
            daily_audio_job,
            time=datetime_time(hour=9, minute=0),
            name="daily_audio_news",
        )
    elif RSS_URL or CHANNEL_ID:
        logging.warning("RSS job disabled: set both RSS_URL and CHANNEL_ID.")
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("users", active_users))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("add", add_credit))
    app.add_handler(CallbackQueryHandler(show_plans, pattern="^plans$"))
    app.add_handler(CallbackQueryHandler(show_me, pattern="^me$"))
    app.add_handler(CallbackQueryHandler(audio_sub_menu, pattern="^audio_sub$"))
    app.add_handler(CallbackQueryHandler(audio_buy, pattern="^audio_buy(?::audio_sub_(m1|m3|y1))?$"))
    app.add_handler(CallbackQueryHandler(enterprise_buy, pattern="^enterprise_buy$"))
    app.add_handler(CallbackQueryHandler(audio_toggle, pattern="^audio_toggle$"))
    app.add_handler(CallbackQueryHandler(buy, pattern="^buy:"))
    app.add_handler(CallbackQueryHandler(admin_decision, pattern="^(ok|no):"))
    app.add_handler(CallbackQueryHandler(choose_lang, pattern="^lang:"))
    app.add_handler(MessageHandler(filters.PHOTO, receipt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, got_text))
    app.run_polling()


if __name__ == "__main__":
    main()
