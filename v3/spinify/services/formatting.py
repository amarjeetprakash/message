"""Formatting helpers: small caps, progress bars, durations, timezones."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pytz

_SMALL_CAPS = {
    "a": "ᴀ", "b": "ʙ", "c": "ᴄ", "d": "ᴅ", "e": "ᴇ",
    "f": "ꜰ", "g": "ɢ", "h": "ʜ", "i": "ɪ", "j": "ᴊ",
    "k": "ᴋ", "l": "ʟ", "m": "ᴍ", "n": "ɴ", "o": "ᴏ",
    "p": "ᴘ", "q": "ǫ", "r": "ʀ", "s": "ꜱ", "t": "ᴛ",
    "u": "ᴜ", "v": "ᴠ", "w": "ᴡ", "x": "x", "y": "ʏ",
    "z": "ᴢ",
}

_SYSTEM_PREFIXES = (
    "/start",
    "group message scheduler",
    "saved messages summary",
    "health check report",
    "send check report",
)


def to_small_caps(text: str) -> str:
    """Convert plain text to Small Caps while preserving URLs and @mentions."""
    if not text:
        return text

    def _word(word: str) -> str:
        low = word.lower()
        if low.startswith(("http://", "https://", "t.me/", "@")):
            return word
        out = []
        first = True
        for ch in word:
            if ch.isalpha():
                if first:
                    out.append(ch.upper())
                    first = False
                else:
                    out.append(_SMALL_CAPS.get(ch.lower(), ch))
            else:
                out.append(ch)
        return "".join(out)

    return "\n".join(" ".join(_word(w) for w in line.split(" ")) for line in text.split("\n"))


def progress_bar(ratio: float, length: int = 10) -> str:
    clamped = max(0.0, min(1.0, float(ratio)))
    filled = int(round(clamped * length))
    return "█" * filled + "░" * (length - filled)


def format_duration(seconds: float) -> str:
    secs = max(0, int(seconds))
    if secs < 60:
        return f"{secs}s"
    mins, rem_s = divmod(secs, 60)
    if mins < 60:
        return f"{mins}m {rem_s}s" if rem_s else f"{mins}m"
    hours, rem_m = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    days, rem_h = divmod(hours, 24)
    return f"{days}d {rem_h}h" if rem_h else f"{days}d"


def format_time_left(expires_at: Optional[datetime]) -> str:
    if not isinstance(expires_at, datetime):
        return "—"
    delta = (expires_at - datetime.utcnow()).total_seconds()
    if delta <= 0:
        return "Expired"
    return format_duration(delta)


def format_dt(dt: Optional[datetime], tz_name: str = "Asia/Kolkata", fmt: str = "%d %b %H:%M") -> str:
    if not isinstance(dt, datetime):
        return "—"
    try:
        tz = pytz.timezone(tz_name)
    except Exception:
        tz = pytz.timezone("Asia/Kolkata")
    aware = dt if dt.tzinfo else pytz.utc.localize(dt)
    return aware.astimezone(tz).strftime(fmt)


def is_system_message(msg) -> bool:
    """Return True if a Saved Messages item looks like a legacy bot command/status log."""
    text = (getattr(msg, "text", None) or "").strip()
    if not text:
        return False
    low = text.lower()
    return any(low.startswith(p) for p in _SYSTEM_PREFIXES) and len(text) < 250
