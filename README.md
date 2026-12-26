# ربات تلگرام دانلود ویدیو از TikTok، Instagram و Pinterest

ربات تلگرامی که با دریافت لینک ویدیو از **TikTok**، **Instagram**، **Pinterest** یا **YouTube**، ویدیو را دانلود و در چت ارسال می‌کند.

## قابلیت‌ها

- دانلود ویدیوهای TikTok (لینک معمولی و لینک کوتاه `vt.tiktok.com`)
- دانلود پست‌ها و Reels اینستاگرام (و جدیدترین ویدیوی صفحه‌ی شخصی)
- دانلود ویدیوهای Pinterest (لینک معمولی و `pin.it`)
- ارسال ویدیو با قابلیت پخش مستقیم (streaming)
- بررسی حجم فایل قبل از ارسال (محدودیت ۵۰ مگابایتی Bot API)
- پیام‌های خطای فارسی و مدیریت خطاها

## پیش‌نیازها

- Python 3.10+
- `ffmpeg` (برای ادغام ویدیو و صدا در yt-dlp)
- یک ربات تلگرام از [@BotFather](https://t.me/BotFather)

## نصب و اجرا

```bash
cd telegram-downloader-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# BOT_TOKEN را در فایل .env قرار دهید

python bot.py
```

## تنظیمات (فایل `.env`)

| متغیر | توضیح |
|---|---|
| `BOT_TOKEN` | توکن ربات (الزامی) |
| `COOKIES_FILE` | مسیر فایل `cookies.txt` برای پست‌های خصوصی/محدود (اختیاری) |
| `MAX_FILE_SIZE_MB` | حداکثر حجم قابل ارسال، پیش‌فرض ۵۰ |

## دریافت کوکی (اختیاری)

برای دانلود پست‌های خصوصی یا محتوای محدود اینستاگرام، با افزونه‌ای مثل
*Get cookies.txt LOCALLY* از حساب اینستاگرام خود فایل `cookies.txt` بگیرید و
مسیر آن را در `COOKIES_FILE` قرار دهید.

## استقرار روی Railway

1. پروژه را در یک ریپازیتوری GitHub قرار دهید (پوشه `telegram-downloader-bot`).
2. در [Railway](https://railway.app) → **New Project** → **Deploy from GitHub repo**.
3. در تب **Variables** متغیر `BOT_TOKEN` را اضافه کنید (و در صورت نیاز `COOKIES_FILE` / `MAX_FILE_SIZE_MB`).
4. Railway به‌صورت خودکار با `nixpacks.toml` و `Procfile` پروژه را build و اجرا می‌کند.

> نکته: فایل `.env` را در گیت push نکنید؛ متغیرها را در داشبورد Railway وارد کنید.
> برای کوکی، می‌توانید محتوای `cookies.txt` را در متغیر `COOKIES_CONTENT` بگذارید و در کد از آن استفاده کنید (در صورت نیاز اضافه می‌شود).

## نکات

- محدودیت ۵۰ مگابایتی مربوط به Bot API رسمی تلگرام است. اگر سرور Bot API محلی
  (`telegram-bot-api`) اجرا کنید، می‌توانید `MAX_FILE_SIZE_MB` را تا ۲۰۰۰ افزایش دهید
  و `base_url` را در `bot.py` تنظیم کنید.
- این ربات برای استفاده شخصی است؛ محتوای دارای حق نشر را بدون اجازه دانلود نکنید.


## پنل مدیریت

در Railway این متغیرها را تنظیم کن:

- `ADMIN_ID`: آیدی عددی خودت (مثلاً از @userinfobot بگیر)
- `ADMIN_CODE`: یک کد/توکن دلخواه برای ورود به پنل

سپس در چت خصوصی ربات بزن: `/p <ADMIN_CODE>`

امکانات پنل: ارسال پیام همگانی، پیام به یک کاربر، اخراج و رفع اخراج کاربر، لیست کاربران و لیست گروه‌ها.
