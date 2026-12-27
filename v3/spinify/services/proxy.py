"""Per-account & global proxy parser supporting SOCKS5, SOCKS4, HTTP, and MTProto."""

from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import urlparse

from spinify.core.config import get_settings


def parse_proxy_url(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Parse a proxy URL into Telethon-compatible dict or tuple config.

    Supported formats:
      - socks5://user:pass@host:port
      - socks5://host:port
      - socks4://host:port
      - http://user:pass@host:port
      - mtproto://host:port?secret=HEX
    """
    text = (raw or "").strip()
    if not text:
        return None
    if "://" not in text:
        return None

    parsed = urlparse(text)
    scheme = (parsed.scheme or "").lower()
    host = parsed.hostname
    port = parsed.port
    if not host or not port:
        return None

    if scheme == "mtproto":
        from urllib.parse import parse_qs

        qs = parse_qs(parsed.query)
        secret = (qs.get("secret") or [""])[0].strip()
        if not secret:
            return None
        return {"kind": "mtproto", "proxy": (host, int(port), secret)}

    if scheme in ("socks5", "socks5h", "socks4", "http", "https"):
        proxy_type = "socks5" if scheme.startswith("socks5") else ("socks4" if scheme == "socks4" else "http")
        cfg: Dict[str, Any] = {
            "proxy_type": proxy_type,
            "addr": host,
            "port": int(port),
            "rdns": True,
        }
        if parsed.username:
            cfg["username"] = parsed.username
        if parsed.password:
            cfg["password"] = parsed.password
        return {"kind": "socks_http", "proxy": cfg}

    return None


def resolve_telethon_proxy_kwargs(account_proxy_url: Optional[str] = None) -> Dict[str, Any]:
    """Return Telethon TelegramClient proxy kwargs (account override -> global fallback)."""
    settings = get_settings()
    candidates = [account_proxy_url, settings.telegram_proxy_url]

    for url in candidates:
        parsed = parse_proxy_url(url)
        if not parsed:
            continue
        if parsed["kind"] == "mtproto":
            from telethon.network import ConnectionTcpMTProxyRandomizedIntermediate

            return {
                "connection": ConnectionTcpMTProxyRandomizedIntermediate,
                "proxy": parsed["proxy"],
            }
        return {"proxy": parsed["proxy"]}

    # Legacy MTProto env trio fallback
    if settings.telegram_proxy_server and settings.telegram_proxy_port and settings.telegram_proxy_secret:
        from telethon.network import ConnectionTcpMTProxyRandomizedIntermediate

        return {
            "connection": ConnectionTcpMTProxyRandomizedIntermediate,
            "proxy": (
                settings.telegram_proxy_server,
                settings.telegram_proxy_port,
                settings.telegram_proxy_secret,
            ),
        }

    return {}


def mask_proxy_url(raw: Optional[str]) -> str:
    parsed = urlparse((raw or "").strip())
    if not parsed.scheme or not parsed.hostname:
        return "None"
    port = f":{parsed.port}" if parsed.port else ""
    auth = "***@" if parsed.username else ""
    return f"{parsed.scheme}://{auth}{parsed.hostname}{port}"
