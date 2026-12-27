"""Executive HTML log-channel card formatters with clear failure diagnostics & fix hints."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from spinify.core.config import get_settings
from spinify.core.security import escape_html, mask_phone
from spinify.services.error_mapper import get_fix_hint
from spinify.services.formatting import format_dt, format_duration


def _stamp() -> str:
    tz = get_settings().timezone
    return format_dt(datetime.utcnow(), tz_name=tz, fmt="%d %b %Y · %H:%M")


def _card(icon: str, title: str, badge: str, rows: list[tuple[str, str]], note: str = "") -> str:
    brand = escape_html(get_settings().brand_name)
    body = "\n".join(f"<b>{escape_html(k)}</b>  {v}" for k, v in rows)
    footer = f"\n\n{note}" if note else ""
    return (
        f"{icon} <b>{escape_html(title)}</b>  ·  <code>{escape_html(badge)}</code>\n"
        f"<blockquote>{body}</blockquote>"
        f"{footer}\n"
        f"<i>{brand} · {_stamp()}</i>"
    )


def fmt_worker_started(worker_id: str, account_count: int = 0) -> str:
    return _card(
        "⚡",
        "WORKER ONLINE",
        "SYSTEM",
        [
            ("Worker", f"<code>{escape_html(worker_id)}</code>"),
            ("Accounts", f"<code>{account_count}</code> active"),
            ("Status", "Monitoring & sending"),
        ],
    )


def fmt_new_user(user_id: int, username: Optional[str] = None, referred_by: Optional[int] = None) -> str:
    rows = [
        ("User ID", f"<code>{user_id}</code>"),
        ("Username", f"@{escape_html(username)}" if username else "<i>none</i>"),
    ]
    if referred_by:
        rows.append(("Referred By", f"<code>{referred_by}</code>"))
    return _card("👤", "NEW USER JOINED", "SIGNUP", rows)


def fmt_account_connected(user_id: int, phone: str) -> str:
    return _card(
        "🟢",
        "ACCOUNT CONNECTED",
        "LOGIN",
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Status", "Ready to schedule"),
        ],
    )


def fmt_account_disconnected(user_id: int, phone: str, reason: str = "User requested") -> str:
    return _card(
        "🔴",
        "ACCOUNT DISCONNECTED",
        "LOGOUT",
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Reason", escape_html(reason)),
        ],
    )


def fmt_send_failure(
    user_id: int,
    phone: str,
    chat_id: int,
    chat_title: str,
    error_code: str,
    display_message: str,
    fail_scope: str = "group",
    fix_hint: Optional[str] = None,
) -> str:
    hint = fix_hint or get_fix_hint(error_code)
    action = "Group auto-paused" if fail_scope == "group" else "Account pause protection"
    return _card(
        "⚠️",
        "DELIVERY FAILED",
        error_code.upper(),
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Group", f"{escape_html((chat_title or str(chat_id))[:45])} (<code>{chat_id}</code>)"),
            ("Scope", f"<code>{fail_scope.upper()}</code>"),
            ("Reason", escape_html(display_message[:140])),
            ("Action", escape_html(action)),
        ],
        note=f"💡 <b>Fix:</b> {escape_html(hint)}",
    )


def fmt_flood_wait(user_id: int, phone: str, wait_seconds: int, padded_seconds: int, chat_id: int) -> str:
    return _card(
        "⏳",
        "FLOOD WAIT DETECTED",
        "WARN",
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Group ID", f"<code>{chat_id}</code>"),
            ("Telegram Wait", f"<code>{format_duration(wait_seconds)}</code>"),
            ("Cooldown Set", f"<code>{format_duration(padded_seconds)}</code> (with safety buffer)"),
        ],
        note=f"💡 <b>Fix:</b> {escape_html(get_fix_hint('FLOOD_WAIT'))}",
    )


def fmt_peer_flood(user_id: int, phone: str, cooldown_until: datetime) -> str:
    tz = get_settings().timezone
    return _card(
        "🚨",
        "PEER FLOOD RESTRICTION",
        "CRITICAL",
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Paused Until", f"<code>{escape_html(format_dt(cooldown_until, tz))}</code>"),
            ("Protection", "Groups preserved (not deleted)"),
        ],
        note=f"💡 <b>Fix:</b> {escape_html(get_fix_hint('PEER_FLOOD'))}",
    )


def fmt_session_fatal(user_id: int, phone: str, error_code: str, reason: str) -> str:
    return _card(
        "🛑",
        "SESSION DISABLED",
        "CRITICAL",
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Code", f"<code>{escape_html(error_code)}</code>"),
            ("Reason", escape_html(reason[:160])),
        ],
        note=f"💡 <b>Fix:</b> {escape_html(get_fix_hint(error_code))}",
    )


def fmt_payment_event(
    record_id: str,
    user_id: int,
    plan_type: str,
    amount_inr: float,
    status: str,
    reference: str = "",
) -> str:
    icons = {"pending": "🧾", "verified": "✅", "rejected": "❌"}
    rows = [
        ("Order", f"<code>{escape_html(record_id)}</code>"),
        ("User ID", f"<code>{user_id}</code>"),
        ("Plan", f"{escape_html(plan_type)} · <b>₹{amount_inr:.0f}</b>"),
    ]
    if reference:
        rows.append(("Ref", f"<code>{escape_html(reference[:60])}</code>"))
    note = f"Approve: <code>/approve {escape_html(record_id)}</code>" if status == "pending" else ""
    return _card(icons.get(status, "💰"), f"PAYMENT {status.upper()}", "BILLING", rows, note=note)


def fmt_group_auto_removed(
    user_id: int,
    phone: str,
    chat_id: int,
    chat_title: str,
    error_code: str,
    fail_count: int,
) -> str:
    return _card(
        "🗑",
        "GROUP AUTO-REMOVED",
        error_code.upper(),
        [
            ("User ID", f"<code>{user_id}</code>"),
            ("Account", f"<code>{escape_html(mask_phone(phone))}</code>"),
            ("Group", f"{escape_html((chat_title or str(chat_id))[:45])} (<code>{chat_id}</code>)"),
            ("Fail Count", f"<code>{fail_count}</code> consecutive fails"),
            ("Result", "Removed cleanly from DB to stop repeated errors"),
        ],
    )


def fmt_admin_action(actor_id: int, action: str, details: str) -> str:
    return _card(
        "🛡",
        "ADMIN ACTION",
        "OWNER",
        [
            ("Actor", f"<code>{actor_id}</code>"),
            ("Action", escape_html(action)),
            ("Details", escape_html(details[:180])),
        ],
    )
