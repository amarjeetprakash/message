"""Telethon client factory with per-account API credentials & proxy support."""

from __future__ import annotations

from typing import Any, Dict

from telethon import TelegramClient
from telethon.sessions import StringSession

from spinify.core.config import get_settings
from spinify.services.proxy import resolve_telethon_proxy_kwargs


def build_telethon_client(session_doc: Dict[str, Any]) -> TelegramClient:
    s = get_settings()
    api_id = int(session_doc.get("api_id") or s.api_id)
    api_hash = str(session_doc.get("api_hash") or s.api_hash)
    session_str = session_doc.get("session_string") or ""
    if not api_id or not api_hash:
        raise ValueError("Missing Telegram API_ID / API_HASH for session.")

    proxy_kwargs = resolve_telethon_proxy_kwargs(session_doc.get("proxy_url"))
    return TelegramClient(
        StringSession(session_str),
        api_id,
        api_hash,
        device_model="Spinify Cloud",
        system_version="Linux 6.1",
        app_version="3.0.0",
        auto_reconnect=True,
        connection_retries=3,
        retry_delay=3,
        **proxy_kwargs,
    )
