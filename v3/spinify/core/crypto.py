"""Transparent Fernet encryption at rest for Telethon session strings (100% V2 backward-compatible)."""

from __future__ import annotations

import logging
from typing import Optional

from .config import get_settings

logger = logging.getLogger(__name__)

_PREFIX = "enc:v1:"
_cached_fernet = None
_cached_key: Optional[str] = None


def _get_fernet():
    global _cached_fernet, _cached_key
    key = (get_settings().session_encryption_key or "").strip()
    if not key:
        return None
    if _cached_fernet is not None and _cached_key == key:
        return _cached_fernet
    try:
        from cryptography.fernet import Fernet

        _cached_fernet = Fernet(key.encode("utf-8"))
        _cached_key = key
        return _cached_fernet
    except Exception as exc:
        logger.error(f"Invalid SESSION_ENCRYPTION_KEY (expected Fernet base64 key): {exc}")
        return None


def encrypt_session(raw: str) -> str:
    """Encrypt a session string if SESSION_ENCRYPTION_KEY is configured; otherwise return as-is."""
    if not raw or raw.startswith(_PREFIX):
        return raw
    f = _get_fernet()
    if f is None:
        return raw
    return _PREFIX + f.encrypt(raw.encode("utf-8")).decode("utf-8")


def decrypt_session(stored: str) -> str:
    """Decrypt an `enc:v1:` session string, or pass through legacy plaintext V2 sessions unchanged."""
    if not stored or not stored.startswith(_PREFIX):
        return stored
    f = _get_fernet()
    if f is None:
        raise RuntimeError("Encrypted session found in DB but SESSION_ENCRYPTION_KEY is not configured.")
    token = stored[len(_PREFIX) :]
    return f.decrypt(token.encode("utf-8")).decode("utf-8")
