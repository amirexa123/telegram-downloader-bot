"""Telegram bot: download TikTok / Instagram / Pinterest videos + admin panel."""

from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime

try:
    from dotenv import load_dotenv
except ImportError:  # dotenv only needed for local .env files
    def load_dotenv(*_args, **_kwargs):
        return False

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction, ChatType
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from downloader import DownloadError, cleanup, download_video, extract_url

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = (os.getenv("BOT_TOKEN") or "").strip()
COOKIES_FILE = (os.getenv("COOKIES_FILE") or "").strip() or None


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        logger.warning("مقدار نامعتبر برای %s=%r؛ از پیش‌فرض %s استفاده شد.", name, raw, default)
        return default


# شناسه عددی ادمین و کد ورود به پنل مدیریت
ADMIN_ID = _env_int("ADMIN_ID", 0)
ADMIN_CODE = (os.getenv("ADMIN_CODE") or "").strip()

# 0 = بدون محدودیت حجم داخلی
MAX_FILE_SIZE_MB = _env_int("MAX_FILE_SIZE_MB", 0)
MAX_FILE_SIZE = MAX_FILE_SIZE_MB * 1024 * 1024 if MAX_FILE_SIZE_MB > 0 else 0

BASE_URL = (os.getenv("BASE_URL") or "").strip() or None
BASE_FILE_URL = (os.getenv("BASE_FILE_URL") or "").strip() or None

if os.getenv("COOKIES_CONTENT"):
    _cookies_path = "/tmp/cookies.txt"
    with open(_cookies_path, "w", encoding="utf-8") as _f:
        _f.write(os.environ["COOKIES_CONTENT"])
    COOKIES_FILE = _cookies_path

# ---------------- Database (SQLite) ----------------
DB_PATH = (os.getenv("DB_PATH") or "/tmp/bot.db").strip()
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute(
    """CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT,
        banned INTEGER DEFAULT 0,
        joined_at TEXT
    )"""
)
db.execute(
    """CREATE TABLE IF NOT EXISTS groups (
        chat_id INTEGER PRIMARY KEY,
        title TEXT,
        username TEXT,
        link TEXT,
        added_at TEXT
    )"""
)
db.commit()


def save_user(user) -> None:
    if not user or user.is_bot:
        return
    db.execute(
        """INSERT INTO users(user_id, username, first_name, banned, joined_at)
           VALUES(?, ?, ?, 0, ?)
           ON CONFLICT(user_id) DO UPDATE SET
             username=excluded.username, first_name=excluded.first_name""",
        (user.id, user.username or "", user.first_name or "", datetime.utcnow().isoformat()),
    )
    db.commit()


def save_group(chat) -> None:
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    link = f"https://t.me/{chat.username}" if getattr(chat, "username", None) else ""
    db.execute(
        """INSERT INTO groups(chat_id, title, username, link, added_at)
           VALUES(?, ?, ?, ?, ?)
           ON CONFLICT(chat_id) DO UPDATE SET
             title=excluded.title, username=excluded.username, link=excluded.link""",
        (chat.id, chat.title or "", chat.username or "", link, datetime.utcnow().isoformat()),
    )
    db.commit()


def is_banned(user_id: int) -> bool:
    row = db.execute("SELECT banned FROM users WHERE user_id=?", (user_id,)).fetchone()
    return bool(row and row[0])


def set_banned(user_id: int, banned: bool) -> bool:
    cur = db.execute("UPDATE users SET banned=? WHERE user_id=?", (1 if banned else 0, user_id))
    db.commit()
    return cur.rowcount > 0


def is_admin(user_id: int) -> bool:
    return ADMIN_ID != 0 and user_id == ADMIN_ID


# ---------------- Keyboards ----------------
PLATFORMS = {
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "pinterest": "Pinterest",
}

MAIN_KEYBOARD = InlineKeyboardMarkup(
    [
        [InlineKeyboardButton("🎵 دانلود از تیک‌تاک", callback_data="dl:tiktok")],
        [InlineKeyboardButton("📸 دانلود از اینستاگرام", callback_data="dl:instagram")],
        [InlineKeyboardButton("📌 دانلود از پینترست", callback_data="dl:pinterest")],
        [InlineKeyboardButton("❓ راهنما", callback_data="help")],
    ]
)

ADMIN_KEYBOARD = InlineKeyboardMarkup(
    [
        [InlineKeyboardButton("📢 ارسال پیام همگانی", callback_data="adm:broadcast")],
        [InlineKeyboardButton("✉️ پیام به یک کاربر", callback_data="adm:dm")],
        [InlineKeyboardButton("🚫 اخراج کاربر", callback_data="adm:ban")],
        [InlineKeyboardButton("✅ رفع اخراج کاربر", callback_data="adm:unban")],
        [InlineKeyboardButton("👥 لیست کاربران", callback_data="adm:users")],
        [InlineKeyboardButton("🗂 لیست گروه‌ها", callback_data="adm:groups")],
        [InlineKeyboardButton("⬅️ بازگشت", callback_data="adm:close")],
    ]
)

BACK_TO_ADMIN = InlineKeyboardMarkup(
    [[InlineKeyboardButton("⬅️ بازگشت به پنل", callback_data="adm:panel")]]
)

WELCOME_TEXT = (
    "سلام! 👋\n"
    "من می‌تونم ویدیوهای TikTok، Instagram و Pinterest رو برات دانلود کنم.\n\n"
    "یکی از دکمه‌های زیر رو بزن و لینک ویدیو رو برام بفرست:"
)

HELP_TEXT = (
    "📖 راهنما:\n"
    "1) یکی از دکمه‌های پلتفرم رو بزن.\n"
    "2) لینک ویدیو رو برام بفرست.\n"
    "3) صبر کن تا ویدیو دانلود و ارسال بشه.\n\n"
    "⚠️ نکته‌ها:\n"
    + (
        f"• حداکثر حجم فایل قابل ارسال {MAX_FILE_SIZE_MB} مگابایته.\n"
        if MAX_FILE_SIZE_MB > 0
        else "• محدودیت حجم داخلی نداریم؛ فقط محدودیت خود Bot API تلگرام اعمال می‌شه.\n"
    )
    + "• پست‌ها و صفحه‌های خصوصی اینستاگرام بدون کوکی قابل دانلود نیستن.\n"
    "• از صفحه‌ی شخصی اینستاگرام فقط جدیدترین ویدیو دانلود می‌شه.\n"
    "• فایل بعد از ارسال فوراً از هارد پاک می‌شه.\n"
    "• فقط ویدیوهای عمومی و بدون نقض کپی‌رایت رو دانلود کن."
)


def _platform_of(url: str) -> str | None:
    low = url.lower()
    if "tiktok" in low:
        return "tiktok"
    if "instagram" in low or "instagr.am" in low:
        return "instagram"
    if "pinterest" in low or "pin.it" in low:
        return "pinterest"
    return None


# ---------------- Handlers ----------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    save_user(update.effective_user)
    save_group(update.effective_chat)
    context.user_data.pop("platform", None)
    await update.message.reply_text(WELCOME_TEXT, reply_markup=MAIN_KEYBOARD)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    save_user(update.effective_user)
    save_group(update.effective_chat)
    await update.message.reply_text(HELP_TEXT, reply_markup=MAIN_KEYBOARD)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    user = update.effective_user
    save_user(user)
    save_group(update.effective_chat)

    if is_banned(user.id):
        await query.edit_message_text("⛔️ شما از ربات اخراج شده‌اید و امکان استفاده ندارید.")
        return

    if data == "help":
        await query.edit_message_text(HELP_TEXT, reply_markup=MAIN_KEYBOARD)
        return

    if data.startswith("dl:"):
        platform = data.split(":", 1)[1]
        if platform not in PLATFORMS:
            return
        context.user_data["platform"] = platform
        context.user_data.pop("admin_state", None)
        await query.edit_message_text(
            f"🔗 لینک ویدیوی {PLATFORMS[platform]} رو برام بفرست:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("⬅️ بازگشت", callback_data="menu")]]
            ),
        )
        return

    if data == "menu":
        context.user_data.pop("platform", None)
        await query.edit_message_text(WELCOME_TEXT, reply_markup=MAIN_KEYBOARD)
        return

    # ---- Admin callbacks ----
    if data.startswith("adm:"):
        if not is_admin(user.id):
            await query.edit_message_text("⛔️ دسترسی ندارید.")
            return
        action = data.split(":", 1)[1]
        await handle_admin_callback(query, context, action)


async def handle_admin_callback(query, context, action: str) -> None:
    context.user_data.pop("platform", None)
    if action == "panel":
        context.user_data.pop("admin_state", None)
        await query.edit_message_text("🛠 پنل مدیریت:", reply_markup=ADMIN_KEYBOARD)
        return
    if action == "close":
        context.user_data.pop("admin_state", None)
        await query.edit_message_text("پنل مدیریت بسته شد.", reply_markup=MAIN_KEYBOARD)
        return
    if action == "broadcast":
        context.user_data["admin_state"] = "broadcast"
        await query.edit_message_text(
            "📢 متن پیام همگانی رو بفرست (برای همه‌ی کاربران غیراخراجی ارسال می‌شه):",
            reply_markup=BACK_TO_ADMIN,
        )
        return
    if action == "dm":
        context.user_data["admin_state"] = "dm_id"
        await query.edit_message_text(
            "✉️ آیدی عددی کاربر مقصد رو بفرست:",
            reply_markup=BACK_TO_ADMIN,
        )
        return
    if action == "ban":
        context.user_data["admin_state"] = "ban_id"
        await query.edit_message_text(
            "🚫 آیدی عددی کاربری که می‌خوای اخراج بشه رو بفرست:",
            reply_markup=BACK_TO_ADMIN,
        )
        return
    if action == "unban":
        context.user_data["admin_state"] = "unban_id"
        await query.edit_message_text(
            "✅ آیدی عددی کاربری که می‌خوای رفع اخراج بشه رو بفرست:",
            reply_markup=BACK_TO_ADMIN,
        )
        return
    if action == "users":
        rows = db.execute(
            "SELECT user_id, username, first_name, banned FROM users ORDER BY joined_at DESC"
        ).fetchall()
        if not rows:
            text = "هیچ کاربری ثبت نشده."
        else:
            lines = [f"👥 کاربران ({len(rows)}):"]
            for uid, uname, fname, banned in rows[:200]:
                uname_txt = f"@{uname}" if uname else "—"
                flag = " 🚫" if banned else ""
                lines.append(f"• {uid} | {uname_txt} | {fname or '—'}{flag}")
            if len(rows) > 200:
                lines.append(f"... و {len(rows) - 200} کاربر دیگر")
            text = "\n".join(lines)
        await query.edit_message_text(text[:4000], reply_markup=BACK_TO_ADMIN)
        return
    if action == "groups":
        rows = db.execute(
            "SELECT chat_id, title, link FROM groups ORDER BY added_at DESC"
        ).fetchall()
        if not rows:
            text = "هیچ گروهی ثبت نشده."
        else:
            lines = [f"🗂 گروه‌ها ({len(rows)}):"]
            for cid, title, link in rows[:200]:
                lines.append(f"• {cid} | {title or '—'} | {link or 'لینک ندارد'}")
            if len(rows) > 200:
                lines.append(f"... و {len(rows) - 200} گروه دیگر")
            text = "\n".join(lines)
        await query.edit_message_text(text[:4000], reply_markup=BACK_TO_ADMIN)
        return


async def admin_panel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    save_user(user)
    if not is_admin(user.id):
        # برای دیگران وجود پنل را افشا نکن
        await update.message.reply_text("دستور نامعتبر است.")
        return
    # اگر ADMIN_CODE تنظیم شده باشد، باید بعد از /p وارد شود
    if ADMIN_CODE:
        parts = (update.message.text or "").split(maxsplit=1)
        if len(parts) < 2 or parts[1].strip() != ADMIN_CODE:
            await update.message.reply_text("🔐 کد مدیریت را وارد کن: /p <code>")
            return
    context.user_data.pop("platform", None)
    context.user_data.pop("admin_state", None)
    await update.message.reply_text("🛠 پنل مدیریت:", reply_markup=ADMIN_KEYBOARD)


async def handle_admin_state(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Returns True if the message was consumed by the admin flow."""
    state = context.user_data.get("admin_state")
    if not state:
        return False
    user = update.effective_user
    if not is_admin(user.id):
        context.user_data.pop("admin_state", None)
        return False

    message = update.effective_message
    text = (message.text or "").strip()

    if state == "broadcast":
        context.user_data.pop("admin_state", None)
        rows = db.execute("SELECT user_id FROM users WHERE banned=0").fetchall()
        sent = failed = 0
        await message.reply_text(f"⏳ در حال ارسال به {len(rows)} کاربر...")
        for (uid,) in rows:
            try:
                await context.bot.send_message(chat_id=uid, text=text)
                sent += 1
            except TelegramError:
                failed += 1
        await message.reply_text(
            f"✅ ارسال همگانی تمام شد.\nموفق: {sent}\nناموفق: {failed}",
            reply_markup=BACK_TO_ADMIN,
        )
        return True

    if state in ("dm_id", "ban_id", "unban_id"):
        try:
            target = int(text)
        except ValueError:
            await message.reply_text("آیدی عددی معتبر بفرست.", reply_markup=BACK_TO_ADMIN)
            return True

        if state == "dm_id":
            context.user_data["admin_state"] = "dm_text"
            context.user_data["admin_target"] = target
            await message.reply_text(
                f"✉️ حالا متن پیام برای کاربر {target} رو بفرست:",
                reply_markup=BACK_TO_ADMIN,
            )
            return True

        if state == "ban_id":
            context.user_data.pop("admin_state", None)
            ok = set_banned(target, True)
            await message.reply_text(
                f"🚫 کاربر {target} اخراج شد." if ok else "کاربر پیدا نشد.",
                reply_markup=BACK_TO_ADMIN,
            )
            return True

        if state == "unban_id":
            context.user_data.pop("admin_state", None)
            ok = set_banned(target, False)
            await message.reply_text(
                f"✅ کاربر {target} رفع اخراج شد." if ok else "کاربر پیدا نشد.",
                reply_markup=BACK_TO_ADMIN,
            )
            return True

    if state == "dm_text":
        context.user_data.pop("admin_state", None)
        target = context.user_data.pop("admin_target", None)
        if not target:
            await message.reply_text("کاربر مقصد مشخص نیست.", reply_markup=BACK_TO_ADMIN)
            return True
        try:
            await context.bot.send_message(chat_id=target, text=text)
            await message.reply_text("✅ پیام ارسال شد.", reply_markup=BACK_TO_ADMIN)
        except TelegramError as exc:
            await message.reply_text(
                f"❌ ارسال ناموفق بود: {exc}", reply_markup=BACK_TO_ADMIN
            )
        return True

    return False


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not message.text:
        return

    save_user(update.effective_user)
    save_group(update.effective_chat)

    if is_banned(update.effective_user.id):
        # در گروه‌ها ساکت باش، در چت خصوصی اطلاع بده
        if update.effective_chat.type == ChatType.PRIVATE:
            await message.reply_text("⛔️ شما از ربات اخراج شده‌اید و امکان استفاده ندارید.")
        return

    # admin flow first
    if await handle_admin_state(update, context):
        return

    url = extract_url(message.text)
    if not url:
        await message.reply_text(
            "لینک معتبر پیدا نکردم. "
            "یه لینک از تیک‌تاک، اینستاگرام یا پینترست بفرست.",
            reply_markup=MAIN_KEYBOARD,
        )
        return

    selected = context.user_data.get("platform")
    detected = _platform_of(url)
    if selected and detected and selected != detected:
        await message.reply_text(
            f"⚠️ این لینک مربوط به {PLATFORMS.get(detected, detected)} است، "
            f"ولی تو {PLATFORMS.get(selected, selected)} رو انتخاب کرده بودی.\n"
            "دکمه‌ی پلتفرم درست رو بزن یا همون لینک رو دوباره بفرست."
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
        try:
            await status_msg.edit_text(f"❌ {exc}")
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        logger.exception("Unexpected error while handling %s", url)
        try:
            await status_msg.edit_text("❌ خطایی رخ داد. لطفاً چند لحظه بعد دوباره تلاش کن.")
        except Exception:  # noqa: BLE001
            pass
    finally:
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
    app.add_handler(CommandHandler("p", admin_panel_cmd))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot started. version=5 (buttons + admin panel, no youtube)")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
