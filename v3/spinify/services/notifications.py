"""Lightweight async Bot API notifications with log-channel deduplication/throttling."""

from __future__ import annotations

import logging
import time
from typing import Dict, Optional

import aiohttp

from spinify.core.config import get_settings

logger = logging.getLogger(__name__)

# Prevents flooding the log channel with identical repeated failures
_dedupe_cache: Dict[str, float] = {}


def _should_send(dedupe_key: Optional[str], cooldown_seconds: float) -> bool:
    if not dedupe_key or cooldown_seconds <= 0:
        return True
    now = time.monotonic()
    last = _dedupe_cache.get(dedupe_key, 0.0)
    if now - last < cooldown_seconds:
        return False
    _dedupe_cache[dedupe_key] = now
    if len(_dedupe_cache) > 5000:
        cutoff = now - 3600.0
        for k in [k for k, v in _dedupe_cache.items() if v < cutoff][:2000]:
            _dedupe_cache.pop(k, None)
    return True


def reset_notification_dedupe() -> None:
    _dedupe_cache.clear()


async def _send_bot_html(chat_id: int, text: str) -> bool:
    s = get_settings()
    if not s.main_bot_token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{s.main_bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(url, json=payload) as resp:
                return resp.status == 200
    except Exception as exc:
        logger.debug(f"Notification send failed to {chat_id}: {exc}")
        return False


async def notify_log_channel(
    html_text: str,
    *,
    dedupe_key: Optional[str] = None,
    cooldown_seconds: float = 0.0,
) -> bool:
    cid = get_settings().log_channel_id
    if not cid:
        return False
    if not _should_send(dedupe_key, cooldown_seconds):
        return False
    return await _send_bot_html(cid, html_text)


async def notify_user(user_id: int, html_text: str) -> bool:
    return await _send_bot_html(user_id, html_text)


async def notify_owner(html_text: str) -> bool:
    oid = get_settings().owner_id
    if not oid:
        return False
    return await _send_bot_html(oid, html_text)
