"""Structured logging with automatic secret/credential redaction."""

from __future__ import annotations

import logging
import re
import sys

_REDACT_PATTERNS = [
    re.compile(r"(mongodb(?:\+srv)?://[^:\s]+:)([^@\s]+)(@)", re.IGNORECASE),
    re.compile(r"(redis(?:s)?://[^:\s]*:)([^@\s]+)(@)", re.IGNORECASE),
    re.compile(r"(\d{6,12}:[A-Za-z0-9_-]{25,50})"),  # Telegram bot tokens
    re.compile(r"(api_hash[\"']?\s*[:=]\s*[\"']?)([a-fA-F0-9]{20,})", re.IGNORECASE),
    re.compile(r"(socks[45]h?://[^:\s]+:)([^@\s]+)(@)", re.IGNORECASE),
]


def redact_secrets(text: str) -> str:
    if not text:
        return text
    out = str(text)
    for pat in _REDACT_PATTERNS:
        if pat.groups == 3:
            out = pat.sub(r"\1***\3", out)
        elif pat.groups == 2:
            out = pat.sub(r"\1***", out)
        else:
            out = pat.sub("<REDACTED_TOKEN>", out)
    return out


class SecretRedactingFilter(logging.Filter):
    """Scrubs tokens, passwords, and hashes from log records before emission."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            clean = redact_secrets(msg)
            if clean != msg:
                record.msg = clean
                record.args = ()
        except Exception:
            pass
        return True


def setup_logging(level: str = "INFO", service_name: str = "spinify") -> logging.Logger:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        fmt = logging.Formatter(
            f"%(asctime)s | {service_name} | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(fmt)
        handler.addFilter(SecretRedactingFilter())
        root.addHandler(handler)
    else:
        for h in root.handlers:
            h.addFilter(SecretRedactingFilter())

    # Silence chatty libraries
    for noisy in (
        "telethon",
        "telethon.network",
        "telethon.crypto",
        "telethon.extensions",
        "httpx",
        "httpcore",
        "aiogram.event",
    ):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return logging.getLogger(service_name)
