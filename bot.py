"""Telegram bot that downloads TikTok / Instagram / Pinterest / YouTube videos."""

from __future__ import annotations

import logging
import os

try:
    from dotenv import load_dotenv
except ImportError:  # dotenv only needed for local .env files
    def load_dotenv(*_args, **_kwargs):
        return False

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from downloader import DownloadError, cleanup, download_video, extract_url

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
COOKIES_FILE = os.getenv("COOKIES_FILE") or None

# روی پلتفرم‌هایی مثل Railway فایل‌سیستم موقتی است؛ می‌توان محتوای کوکی را
# در متغیر محیطی COOKIES_CONTENT قرار داد تا در زمان اجرا فایل ساخته شود.
if os.getenv("COOKIES_CONTENT"):
    _cookies_path = "/tmp/cookies.txt"
    with open(_cookies_path, "w", encoding="utf-8") as _f:
        _f.write(os.environ["COOKIES_CONTENT"])
    COOKIES_FILE = _cookies_path
# 0 = بدون محدودیت حجم (پیش‌فرض).
# توجه: Bot API رسمی تلگرام برای ارسال فایل محدودیت ۵۰ مگابایت دارد؛
# برای فایل‌های بزرگ‌تر باید سرور محلی Bot API (telegram-bot-api) راه‌اندازی کنی
# و آدرسش را در BASE_URL بگذاری (محدودیت تا ۲ گیگابایت).
MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "0"))
MAX_FILE_SIZE = MAX_FILE_SIZE_MB * 1024 * 1024 if MAX_FILE_SIZE_MB > 0 else 0

# آدرس سرور محلی Bot API (اختیاری). مثال: http://localhost:8081/bot
BASE_URL = os.getenv("BASE_URL") or None
BASE_FILE_URL = os.getenv("BASE_FILE_URL") or None

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

WELCOME_TEXT = (
    "سلام! 👋\n"
    "من می‌تونم ویدیوهای TikTok، Instagram، Pinterest و YouTube رو برات دانلود کنم.\n\n"
    "کافیه لینک ویدیو رو برام بفرستی:\n"
    "• TikTok (لینک ویدیو یا لینک کوتاه vt.tiktok.com)\n"
    "• Instagram (پست، Reel، IGTV یا صفحه‌ی شخصی)\n"
    "• Pinterest (پین ویدیویی یا لینک کوتاه pin.it)\n"
    "• YouTube (ویدیو، Shorts یا لینک کوتاه youtu.be)\n\n"
    "دستورها: /help"
)

HELP_TEXT = (
    "📖 راهنما:\n"
    "1) لینک ویدیو از TikTok، Instagram، Pinterest یا YouTube رو کپی کن.\n"
    "2) همون لینک رو برام بفرست.\n"
    "3) صبر کن تا ویدیو دانلود و ارسال بشه.\n\n"
    "⚠️ نکته‌ها:\n"
    + (f"• حداکثر حجم فایل قابل ارسال {MAX_FILE_SIZE_MB} مگابایته.\n"
       if MAX_FILE_SIZE_MB > 0 else
       "• محدودیت حجم داخلی نداریم؛ فقط محدودیت خود Bot API تلگرام اعمال می‌شه.\n")
    +
    "• پست‌ها و صفحه‌های خصوصی اینستاگرام بدون کوکی قابل دانلود نیستن.\n"
    "• از صفحه‌ی شخصی اینستاگرام فقط جدیدترین ویدیو دانلود می‌شه.\n"
    "• فقط ویدیوهای عمومی و بدون نقض کپی‌رایت رو دانلود کن."
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(WELCOME_TEXT)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not message.text:
        return

    url = extract_url(message.text)
    if not url:
        await message.reply_text(
            "لینک معتبر پیدا نکردم. "
            "یه لینک از تیک‌تاک، اینستاگرام، پینترست یا یوتیوب بفرست."
        )
        return

    status_msg = await message.reply_text("⏳ در حال دانلود ویدیو...")
    await message.chat.send_action(ChatAction.UPLOAD_VIDEO)

    result = None
    try:
        result = await download_video(url, COOKIES_FILE)
        size = result.file_path.stat().st_size

        if MAX_FILE_SIZE and size > MAX_FILE_SIZE:
            await status_msg.edit_text(
                f"⚠️ حجم ویدیو ({size / 1024 / 1024:.1f} مگابایت) بیشتر از حد مجاز "
                f"({MAX_FILE_SIZE_MB} مگابایت) است و قابل ارسال نیست."
            )
            return

        caption = f"🎬 {result.title}\n📱 {result.platform}"
        with result.file_path.open("rb") as video_file:
            await message.reply_video(
                video=video_file,
                caption=caption[:1024],
                supports_streaming=True,
                read_timeout=600,
                write_timeout=600,
            )
    except DownloadError as exc:
        await status_msg.edit_text(f"❌ {exc}")
    except Exception:  # noqa: BLE001
        logger.exception("Unexpected error while handling %s", url)
        await status_msg.edit_text("❌ خطایی رخ داد. لطفاً چند لحظه بعد دوباره تلاش کن.")
    finally:
        # فایل دانلودشده بلافاصله بعد از ارسال (یا خطا) از هارد پاک می‌شه
        if result is not None:
            cleanup(result)
        try:
            await status_msg.delete()
        except Exception:  # noqa: BLE001
            pass


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN تنظیم نشده است. فایل .env را از روی .env.example بساز."
        )

    builder = Application.builder().token(BOT_TOKEN)
    if BASE_URL:
        builder = builder.base_url(BASE_URL)
    if BASE_FILE_URL:
        builder = builder.base_file_url(BASE_FILE_URL)
    app = builder.build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot started. version=4 (no-limit + auto-cleanup)")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
