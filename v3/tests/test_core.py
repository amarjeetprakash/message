"""Tests for core config, security, logging redaction, formatting, proxy, and error mapper."""

from __future__ import annotations

from pathlib import Path

from telethon.errors import FloodWaitError, PeerFloodError, ChatWriteForbiddenError

from spinify.core.config import Settings
from spinify.core.logging import redact_secrets
from spinify.core.security import mask_phone, resolve_safe_staged_path, sanitize_filename
from spinify.services.error_mapper import is_group_level_failure, map_telegram_error
from spinify.services.formatting import format_duration, progress_bar, to_small_caps
from spinify.services import payments as payment_svc
from spinify.services.proxy import mask_proxy_url, parse_proxy_url
from spinify.services.referrals import extract_referral_code


def test_secret_redaction():
    raw = "mongodb+srv://admin:s3cr3tPass@cluster.mongodb.net/db token=12345678:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345"
    clean = redact_secrets(raw)
    assert "s3cr3tPass" not in clean
    assert "ABCDEFGHIJKLMNOPQRSTUVWXYZ" not in clean
    assert "<REDACTED_TOKEN>" in clean


def test_mask_phone():
    assert mask_phone("+919876543210", True) == "+919••••210"
    assert mask_phone("+919876543210", False) == "+919876543210"


def test_safe_staged_path_blocks_traversal(tmp_path: Path):
    uid = 42
    user_dir = tmp_path / str(uid)
    user_dir.mkdir(parents=True)
    good = user_dir / "ad_1.jpg"
    good.write_bytes(b"ok")

    assert resolve_safe_staged_path(str(good), uid, tmp_path) == good.resolve()
    # Cross-user or traversal attempt must be rejected
    assert resolve_safe_staged_path(str(tmp_path / "99" / "secret.jpg"), uid, tmp_path) is None
    assert resolve_safe_staged_path(str(user_dir / ".." / "99" / "x.jpg"), uid, tmp_path) is None


def test_sanitize_filename():
    assert sanitize_filename("../../evil file!.jpg") == "evil_file_.jpg"


def test_small_caps_preserves_handles_and_urls():
    out = to_small_caps("Hello @SpinifyAd visit https://t.me/spinify")
    assert "@SpinifyAd" in out
    assert "https://t.me/spinify" in out
    assert out.startswith("Hᴇʟʟᴏ")


def test_progress_bar_and_duration():
    assert progress_bar(0.5, 10) == "█████░░░░░"
    assert format_duration(45) == "45s"
    assert format_duration(125) == "2m 5s"
    assert format_duration(90000) == "1d 1h"


def test_proxy_parser():
    p_socks = parse_proxy_url("socks5://user:pass@1.2.3.4:1080")
    assert p_socks and p_socks["kind"] == "socks_http"
    assert p_socks["proxy"]["proxy_type"] == "socks5"
    assert p_socks["proxy"]["username"] == "user"
    assert "***@" in mask_proxy_url("socks5://user:pass@1.2.3.4:1080")

    p_mt = parse_proxy_url("mtproto://example.com:443?secret=dd123456")
    assert p_mt and p_mt["kind"] == "mtproto"
    assert p_mt["proxy"] == ("example.com", 443, "dd123456")

    assert parse_proxy_url("invalid-proxy") is None


def test_error_mapper_classification():
    fw = FloodWaitError(request=None, capture=45)
    m = map_telegram_error(fw)
    assert m["error_code"] == "FLOOD_WAIT"
    assert m["retryable"] is True
    assert not is_group_level_failure(m["error_code"])

    pf = map_telegram_error(PeerFloodError(request=None))
    assert pf["error_code"] == "PEER_FLOOD"
    assert not is_group_level_failure("PEER_FLOOD")

    cw = map_telegram_error(ChatWriteForbiddenError(request=None))
    assert cw["error_code"] == "PERMISSION_DENIED"
    assert is_group_level_failure(cw["error_code"])


def test_settings_validation():
    s = Settings(main_bot_token="", mongodb_uri="")
    try:
        s.validate_for("main_bot")
        assert False, "Expected RuntimeError"
    except RuntimeError as exc:
        assert "MAIN_BOT_TOKEN" in str(exc)
        assert "MONGODB_URI" in str(exc)


def test_referral_code_extract():
    assert extract_referral_code("ref_sp1234ab") == "SP1234AB"
    assert extract_referral_code("other") is None
    assert extract_referral_code(None) is None


def test_payments_service_has_no_qr_helpers():
    assert not hasattr(payment_svc, "generate_upi_qr_png")
    assert not hasattr(payment_svc, "build_upi_uri")
