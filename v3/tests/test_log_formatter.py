"""Tests for formatted HTML log channel cards, fix hints, and notification throttling."""

from __future__ import annotations

from datetime import datetime

from spinify.services import log_formatter as lf
from spinify.services import notifications
from spinify.services.error_mapper import get_fix_hint, is_ad_level_failure, is_group_level_failure, map_telegram_error
from telethon.errors import ChatWriteForbiddenError


def test_top_five_fails_txt_errors_classified():
    e1 = map_telegram_error(Exception("The specified message ID is invalid or you can't do that operation on such message"))
    assert e1["error_code"] == "MESSAGE_DELETED" and is_ad_level_failure(e1["error_code"])

    e2 = map_telegram_error(Exception("RPCError 400: TOPIC_CLOSED (caused by ForwardMessagesRequest)"))
    assert e2["error_code"] == "TOPIC_CLOSED" and is_group_level_failure(e2["error_code"])

    e3 = map_telegram_error(Exception("Could not find the input entity for PeerUser(user_id=1)"))
    assert e3["error_code"] == "ENTITY_NOT_FOUND" and is_group_level_failure(e3["error_code"])

    e4 = map_telegram_error(Exception("You join the discussion group before commenting"))
    assert e4["error_code"] == "DISCUSSION_GROUP_REQUIRED" and is_group_level_failure(e4["error_code"])

    e5 = map_telegram_error(Exception("The message cannot be empty unless a file is provided"))
    assert e5["error_code"] == "EMPTY_MESSAGE" and is_ad_level_failure(e5["error_code"])

    assert "GROUP AUTO-REMOVED" in lf.fmt_group_auto_removed(1, "+919876543210", -1001, "Dead", "TOPIC_CLOSED", 3)


def test_error_mapper_includes_fix_hint():
    mapped = map_telegram_error(ChatWriteForbiddenError(request=None))
    assert mapped["error_code"] == "PERMISSION_DENIED"
    assert mapped["fix_hint"] == get_fix_hint("PERMISSION_DENIED")
    assert "muted" in mapped["fix_hint"].lower()


def test_failure_log_card_formatting_and_escaping():
    card = lf.fmt_send_failure(
        user_id=101,
        phone="+919876543210",
        chat_id=-100123456,
        chat_title="Promo <Test> & Co",
        error_code="PERMISSION_DENIED",
        display_message="No permission to send messages.",
        fail_scope="group",
    )
    assert "DELIVERY FAILED" in card
    assert "PERMISSION_DENIED" in card
    assert "Promo &lt;Test&gt; &amp; Co" in card
    assert "+919••••210" in card
    assert "Group auto-paused" in card
    assert "Fix:" in card


def test_critical_and_lifecycle_cards():
    fw = lf.fmt_flood_wait(1, "+919876543210", 60, 68, -1001)
    assert "FLOOD WAIT DETECTED" in fw and "1m 8s" in fw

    pf = lf.fmt_peer_flood(1, "+919876543210", datetime(2026, 12, 27, 12, 0))
    assert "PEER FLOOD RESTRICTION" in pf and "Groups preserved" in pf

    sf = lf.fmt_session_fatal(1, "+919876543210", "SESSION_INVALID", "Revoked")
    assert "SESSION DISABLED" in sf and "Login Bot" in sf

    pay = lf.fmt_payment_event("PAY-ABC123", 1, "month", 399.0, "pending", "UTR99")
    assert "/approve PAY-ABC123" in pay

    adm = lf.fmt_admin_action(999, "Group Limit", "Prem → 250")
    assert "ADMIN ACTION" in adm

    assert "ACCOUNT CONNECTED" in lf.fmt_account_connected(1, "+919876543210")
    assert "ACCOUNT DISCONNECTED" in lf.fmt_account_disconnected(1, "+919876543210")
    assert "NEW USER JOINED" in lf.fmt_new_user(1, "alice", referred_by=2)
    assert "WORKER ONLINE" in lf.fmt_worker_started("w1", 5)


async def test_log_channel_dedupe_throttles_repeated_failures(monkeypatch):
    sent = []

    async def _fake_send(chat_id: int, text: str) -> bool:
        sent.append((chat_id, text))
        return True

    monkeypatch.setenv("LOG_CHANNEL_ID", "-100999")
    from spinify.core.config import reset_settings_cache

    reset_settings_cache()
    notifications.reset_notification_dedupe()
    monkeypatch.setattr(notifications, "_send_bot_html", _fake_send)
    try:
        ok1 = await notifications.notify_log_channel("fail1", dedupe_key="fail:1:-100", cooldown_seconds=600)
        ok2 = await notifications.notify_log_channel("fail2", dedupe_key="fail:1:-100", cooldown_seconds=600)
        ok3 = await notifications.notify_log_channel("fail3", dedupe_key="fail:1:-200", cooldown_seconds=600)
        assert (ok1, ok2, ok3) == (True, False, True)
        assert len(sent) == 2
    finally:
        notifications.reset_notification_dedupe()
        reset_settings_cache()
