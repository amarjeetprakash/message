"""Tests for Pack A (clean menus), Pack B (FloodWait auto-pause & completion DM), and Pack C (Fernet crypto)."""

from __future__ import annotations

from datetime import datetime, timedelta

from cryptography.fernet import Fernet

from spinify.bot_main import keyboards as kb
from spinify.core import crypto
from spinify.core.config import reset_settings_cache
from spinify.engine.antiban import AdaptiveDelayController


def test_fernet_session_encryption_and_legacy_passthrough(monkeypatch):
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setenv("SESSION_ENCRYPTION_KEY", key)
    reset_settings_cache()
    try:
        raw = "1BVtsOHwBuEXAMPLE_SESSION_STRING"
        enc = crypto.encrypt_session(raw)
        assert enc.startswith("enc:v1:") and raw not in enc
        assert crypto.decrypt_session(enc) == raw
        # Double-encrypt is a safe no-op
        assert crypto.encrypt_session(enc) == enc
        # Legacy plaintext V2 session passes through cleanly
        assert crypto.decrypt_session("PLAIN_V2_SESSION") == "PLAIN_V2_SESSION"
    finally:
        reset_settings_cache()


def test_flood_wait_auto_pause_1h_window():
    ctrl = AdaptiveDelayController(base_gap=20)
    t0 = datetime(2026, 12, 27, 10, 0, 0)
    ctrl.on_flood_wait(30, now=t0)
    ctrl.on_flood_wait(45, now=t0 + timedelta(minutes=10))
    assert not ctrl.should_auto_pause(limit=3, now=t0 + timedelta(minutes=15))

    ctrl.on_flood_wait(60, now=t0 + timedelta(minutes=20))
    assert ctrl.should_auto_pause(limit=3, now=t0 + timedelta(minutes=21))

    # After 70 minutes, the oldest FloodWait aged out of the 1h window
    assert not ctrl.should_auto_pause(limit=3, now=t0 + timedelta(minutes=70))


def test_clean_redesigned_keyboards():
    hk = kb.home_kb(is_admin=True, primary_cta={"text": "⏸ Pause Campaign", "callback_data": "nav:campaign_toggle:pause:home"})
    labels = [btn.text for row in hk.inline_keyboard for btn in row]
    assert "📊 Stats" in labels and "💎 Plan" in labels and "🎁 Refer" in labels
    assert "Dashboard" not in " ".join(labels)

    ak = kb.ads_menu_kb(has_ads=True)
    ad_labels = " ".join(btn.text for row in ak.inline_keyboard for btn in row)
    assert "Wipe" not in ad_labels

    gk = kb.groups_menu_kb(has_groups=True)
    g_labels = " ".join(btn.text for row in gk.inline_keyboard for btn in row)
    assert "Browse Groups" in g_labels

    bk_empty = kb.billing_menu_kb(has_history=False)
    assert "History" not in " ".join(btn.text for row in bk_empty.inline_keyboard for btn in row)
    bk_with = kb.billing_menu_kb(has_history=True)
    assert "History" in " ".join(btn.text for row in bk_with.inline_keyboard for btn in row)

    sk = kb.support_menu_kb()
    assert "Guide & FAQ" in " ".join(btn.text for row in sk.inline_keyboard for btn in row)

    admk = kb.admin_menu_kb()
    assert "Global Settings" in " ".join(btn.text for row in admk.inline_keyboard for btn in row)
