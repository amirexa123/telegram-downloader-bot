"""Core download logic for TikTok / Instagram / Pinterest / YouTube using yt-dlp."""

from __future__ import annotations

import asyncio
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import yt_dlp

URL_RE = re.compile(r"https?://[^\s<>\"']+")

SUPPORTED_HOSTS = {
    # TikTok
    "tiktok.com", "vt.tiktok.com", "vm.tiktok.com",
    # Instagram
    "instagram.com", "instagr.am",
    # Pinterest
    "pinterest.com", "pin.it", "pinterest.co.uk", "pinterest.fr", "pinterest.de",
    # YouTube
    "youtube.com", "youtu.be", "m.youtube.com", "music.youtube.com",
}

# Instagram path segments that are NOT a user profile
_IG_NON_PROFILE = {
    "p", "reel", "reels", "tv", "stories", "explore", "accounts",
    "direct", "about", "developer", "legal", "privacy",
}


def extract_url(text: str) -> Optional[str]:
    """Return the first supported URL found in a message, if any."""
    for match in URL_RE.finditer(text or ""):
        url = match.group(0).rstrip(").,;!?")
        host = re.sub(r"^https?://", "", url).split("/")[0].lower()
        host = host.split(":")[0]
        if any(host == h or host.endswith("." + h) for h in SUPPORTED_HOSTS):
            return url
    return None


def detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if "tiktok" in host:
        return "TikTok"
    if "instagram" in host or "instagr.am" in host:
        return "Instagram"
    if "pinterest" in host or host == "pin.it":
        return "Pinterest"
    if "youtube" in host or "youtu.be" in host:
        return "YouTube"
    return "Video"


def is_instagram_profile(url: str) -> bool:
    """True when the URL points to an Instagram user profile (not a single post)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if "instagram" not in host and "instagr.am" not in host:
        return False
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return False
    first = parts[0].lower()
    if first in _IG_NON_PROFILE:
        return False
    # profile: /username or /username/  (single segment)
    return len(parts) == 1


@dataclass
class DownloadResult:
    file_path: Path
    title: str
    platform: str


class DownloadError(Exception):
    """Raised with a user-friendly Persian message."""


def _build_opts(cookies_file: Optional[str], out_dir: Path, profile: bool = False) -> dict:
    opts = {
        "outtmpl": str(out_dir / "%(id)s.%(ext)s"),
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "noplaylist": not profile,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": True,
        "retries": 3,
        "socket_timeout": 30,
        "nocheckcertificate": True,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0 Safari/537.36"
            )
        },
    }
    if profile:
        # فقط جدیدترین ویدیوی صفحه‌ی شخصی
        opts["playlistend"] = 1
        opts["ignoreerrors"] = True
    if cookies_file and Path(cookies_file).exists():
        opts["cookiefile"] = cookies_file
    return opts


def _pick_media(info: dict, out_dir: Path) -> Path:
    requested = info.get("requested_downloads")
    if requested:
        fp = requested[0].get("filepath")
        if fp and Path(fp).exists():
            return Path(fp)
    candidates = [
        p for p in out_dir.iterdir()
        if p.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
    ]
    if not candidates:
        raise DownloadError("فایل ویدیو بعد از دانلود پیدا نشد.")
    return max(candidates, key=lambda p: p.stat().st_size)


def _download_sync(url: str, cookies_file: Optional[str]) -> DownloadResult:
    out_dir = Path(tempfile.mkdtemp(prefix="tgdl_"))
    profile = is_instagram_profile(url)
    opts = _build_opts(cookies_file, out_dir, profile=profile)
    platform = detect_platform(url)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise DownloadError("ویدیویی در این لینک پیدا نشد.")

            if "entries" in info:  # playlist / profile / carousel -> first entry
                entries = [e for e in info["entries"] if e]
                if not entries:
                    raise DownloadError("ویدیویی در این لینک پیدا نشد.")
                info = entries[0]

            file_path = _pick_media(info, out_dir)
            title = (info.get("title") or "video").strip()[:200]
            return DownloadResult(file_path, title, platform)
    except DownloadError:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    except yt_dlp.utils.DownloadError as exc:
        shutil.rmtree(out_dir, ignore_errors=True)
        msg = str(exc).lower()
        if "private" in msg or "login" in msg or "cookies" in msg or "sign in" in msg:
            raise DownloadError(
                "این پست خصوصی است یا نیاز به ورود دارد. "
                "برای پست‌های خصوصی باید فایل کوکی مرورگر تنظیم شود."
            ) from exc
        if "unavailable" in msg or "not found" in msg or "404" in msg:
            raise DownloadError("این ویدیو در دسترس نیست یا حذف شده است.") from exc
        raise DownloadError("دانلود ناموفق بود. لطفاً لینک را بررسی و دوباره تلاش کنید.") from exc
    except Exception as exc:  # noqa: BLE001
        shutil.rmtree(out_dir, ignore_errors=True)
        raise DownloadError("خطای غیرمنتظره در دانلود رخ داد.") from exc


async def download_video(url: str, cookies_file: Optional[str] = None) -> DownloadResult:
    """Download a video without blocking the event loop."""
    return await asyncio.to_thread(_download_sync, url, cookies_file)


def cleanup(result: DownloadResult) -> None:
    """Remove the temp directory that contains the downloaded file."""
    try:
        parent = result.file_path.parent
        if parent.name.startswith("tgdl_"):
            shutil.rmtree(parent, ignore_errors=True)
        elif result.file_path.exists():
            result.file_path.unlink(missing_ok=True)
    except OSError:
        pass
