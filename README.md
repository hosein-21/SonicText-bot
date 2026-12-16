# SonicText-bot

ربات تلگرام تبدیل متن به صدای ترجمه‌شده.

## راه‌اندازی محلی

به Python 3.12 یا جدیدتر نیاز دارید:

```bash
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

مقادیر زیر را در فایل `.env` وارد کنید، سپس ربات را اجرا کنید:

```bash
venv/bin/python bot.py
```

## پیکربندی

ربات این متغیرها را از محیط اجرا می‌خواند. در اجرای محلی می‌توانید آن‌ها را در `.env` قرار دهید؛ در هاست، آن‌ها را در بخش Environment Variables یا Config Vars ثبت کنید. اگر از GitHub Actions برای اجرای ربات استفاده می‌کنید، مقادیر را به‌عنوان Repository Actions secrets ذخیره کنید و در workflow مربوطه به‌صورت environment variables به برنامه بدهید.

| نام | توضیح |
| --- | --- |
| `BOT_TOKEN` | توکن ربات تلگرام |
| `ADMIN_ID` | آیدی عددی مدیر |
| `FISH_API_KEY` | کلید API سرویس Fish.audio |
| `FISH_VOICE_ID` | شناسه صدای Fish.audio |

هرگز فایل `.env` یا مقادیر Secrets را commit نکنید. CI این مخزن فقط وابستگی‌ها و نحو کد را بررسی می‌کند؛ برای اجرای دائمی ربات از یک هاست worker استفاده کنید که این متغیرها را به فرآیند برنامه می‌دهد.
