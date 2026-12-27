"""Normalized Telethon/RPC error mapper & group-vs-account failure classifier."""

from __future__ import annotations

from typing import Dict, Any

from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    ChannelInvalidError,
    ChannelPrivateError,
    ChatAdminRequiredError,
    ChatWriteForbiddenError,
    FloodWaitError,
    InputUserDeactivatedError,
    InviteHashExpiredError,
    PeerFloodError,
    SessionRevokedError,
    UserBannedInChannelError,
    UsernameInvalidError,
    UsernameNotOccupiedError,
)

_GROUP_LEVEL_MARKERS = (
    "LINK_INVALID",
    "PERMISSION_DENIED",
    "ENTITY_NOT_FOUND",
    "TOPIC_CLOSED",
    "DISCUSSION_GROUP_REQUIRED",
    "CHAT_WRITE_FORBIDDEN",
    "CHAT_SEND_",
    "CHAT_RESTRICTED",
    "CHANNEL_PRIVATE",
    "USER_BANNED_IN_CHANNEL",
    "USER_NOT_PARTICIPANT",
    "USER_KICKED",
    "NOT_JOINED",
    "PAID_MESSAGE_REQUIRED",
    "ALLOW_PAYMENT_REQUIRED",
    "CHAT_ADMIN_REQUIRED",
    "INVITE_HASH_EXPIRED",
    "USERNAME_NOT_OCCUPIED",
    "USERNAME_INVALID",
    "CHANNEL_INVALID",
    "FORBIDDEN",
    "NO PERMISSION",
    "DEAD OR INVALID",
    "SLOWMODE_WAIT",
)


_FIX_HINTS: Dict[str, str] = {
    "FLOOD_WAIT": "Worker will auto-wait and decay delay safely.",
    "PEER_FLOOD": "Account paused for 2h. Check @SpamBot or slow down intervals.",
    "SESSION_INVALID": "Reconnect this account via the Login Bot.",
    "ACCOUNT_DEACTIVATED": "Account banned/deleted by Telegram — remove session.",
    "LINK_INVALID": "Group link expired/invalid — auto-removed immediately.",
    "PERMISSION_DENIED": "Muted/banned in group — auto-removed immediately.",
    "ENTITY_NOT_FOUND": "Unresolvable entity (deleted/not joined) — auto-removed.",
    "NOT_JOINED": "Account kicked or not a member — auto-removed immediately.",
    "PAID_MESSAGE_REQUIRED": "Group requires paid stars — auto-removed immediately.",
    "SLOWMODE_WAIT": "Group slow-mode enabled — skipped safely.",
    "TOPIC_CLOSED": "Forum topic is closed/deleted — auto-removed immediately.",
    "DISCUSSION_GROUP_REQUIRED": "Channel requires joining discussion group — auto-removed.",
    "MESSAGE_DELETED": "Ad deleted or unforwardable — skipped without harming groups.",
    "EMPTY_MESSAGE": "Empty ad message skipped automatically — check Saved Messages.",
    "FORBIDDEN": "Muted, banned, or restricted in group — auto-removed immediately.",
}


def get_fix_hint(error_code: str) -> str:
    return _FIX_HINTS.get((error_code or "").upper(), "Inspect Analytics → Failed Logs or run Health Check.")


def is_ad_level_failure(error_code: str) -> bool:
    """True when the ad message itself is broken (never blame or remove the target group)."""
    return (error_code or "").upper() in {"MESSAGE_DELETED", "EMPTY_MESSAGE"}


def map_telegram_error(exc: Exception) -> Dict[str, Any]:
    """Return normalized {error_code, display_message, severity, retryable, wait_seconds, fix_hint}."""
    raw = str(exc).upper()

    def _pack(code: str, msg: str, severity: str, retryable: bool, wait_seconds: int = 0) -> Dict[str, Any]:
        return {
            "error_code": code,
            "display_message": msg,
            "severity": severity,
            "retryable": retryable,
            "wait_seconds": wait_seconds,
            "fix_hint": get_fix_hint(code),
        }

    if isinstance(exc, FloodWaitError):
        wait = int(getattr(exc, "seconds", 60))
        return _pack("FLOOD_WAIT", f"Rate limited by Telegram. Waiting {wait}s.", "warning", True, wait)

    if isinstance(exc, PeerFloodError) or "PEER_FLOOD" in raw:
        return _pack("PEER_FLOOD", "Account temporarily restricted by Telegram (PeerFlood).", "error", False)

    if isinstance(exc, (AuthKeyUnregisteredError, AuthKeyDuplicatedError, SessionRevokedError)):
        return _pack("SESSION_INVALID", "Session expired or revoked. Please re-login.", "critical", False)

    if isinstance(exc, InputUserDeactivatedError) or "USER_DEACTIVATED" in raw:
        return _pack("ACCOUNT_DEACTIVATED", "Account banned or deactivated by Telegram.", "critical", False)

    if isinstance(exc, (ChannelInvalidError, UsernameNotOccupiedError, UsernameInvalidError, InviteHashExpiredError)):
        return _pack("LINK_INVALID", "Group link is invalid or expired.", "error", False)

    if isinstance(exc, (ChatWriteForbiddenError, ChannelPrivateError, ChatAdminRequiredError, UserBannedInChannelError)):
        return _pack("PERMISSION_DENIED", "No permission to send messages in this group.", "warning", False)

    if "COULD NOT FIND THE INPUT ENTITY" in raw or "INPUT ENTITY NOT FOUND" in raw:
        return _pack("ENTITY_NOT_FOUND", "Could not locate entity (deleted or not joined).", "error", False)

    if "JOIN THE DISCUSSION GROUP" in raw or "DISCUSSION_GROUP" in raw:
        return _pack("DISCUSSION_GROUP_REQUIRED", "Must join discussion group before commenting.", "warning", False)

    if "MESSAGE CANNOT BE EMPTY" in raw or "MESSAGE_EMPTY" in raw:
        return _pack("EMPTY_MESSAGE", "Ad message is empty (no text or media).", "warning", False)

    if "SPECIFIED MESSAGE ID IS INVALID" in raw or "MESSAGE_ID_INVALID" in raw or "FILE_REFERENCE_EXPIRED" in raw:
        return _pack("MESSAGE_DELETED", "Ad message deleted, unforwardable, or media reference expired.", "error", False)

    if any(m in raw for m in ("ALLOW_PAYMENT_REQUIRED", "PAID_MESSAGE")):
        return _pack("PAID_MESSAGE_REQUIRED", "Group requires payment/stars to post.", "warning", False)

    if any(m in raw for m in ("USER_NOT_PARTICIPANT", "USER_KICKED", "CHAT_GUEST_SEND_FORBIDDEN")):
        return _pack("NOT_JOINED", "Account kicked or not a member of this group.", "warning", False)

    if "TOPIC_CLOSED" in raw or "TOPIC_DELETED" in raw:
        return _pack("TOPIC_CLOSED", "Group forum topic is closed or deleted.", "warning", False)

    if "SLOWMODE_WAIT" in raw:
        return _pack("SLOWMODE_WAIT", "Group slow mode is active.", "warning", True)

    if any(m in raw for m in (
        "CHAT_RESTRICTED",
        "CHAT_SEND_PLAIN_FORBIDDEN",
        "CHAT_SEND_MEDIA_FORBIDDEN",
        "CHAT_SEND_PHOTOS_FORBIDDEN",
        "CHAT_SEND_VIDEOS_FORBIDDEN",
        "CHAT_SEND_GIFS_FORBIDDEN",
        "CHAT_SEND_DOCS_FORBIDDEN",
        "CHAT_SEND_STICKERS_FORBIDDEN",
        "CHAT_SEND_INLINE_FORBIDDEN",
        "403",
        "FORBIDDEN",
    )):
        return _pack("FORBIDDEN", "Action forbidden (muted, banned, or restricted).", "warning", False)

    return _pack(type(exc).__name__.upper(), str(exc)[:140] or "Unknown error", "error", True)


def is_group_level_failure(reason: str) -> bool:
    """Return True if the failure belongs to the group (not the account itself)."""
    upper = (reason or "").upper()
    if any(a in upper for a in ("PEER_FLOOD", "FLOOD_WAIT", "SESSION_INVALID", "ACCOUNT_DEACTIVATED")):
        return False
    return any(m in upper for m in _GROUP_LEVEL_MARKERS)


def is_fatal_session_error(exc: Exception) -> bool:
    return isinstance(
        exc,
        (AuthKeyUnregisteredError, AuthKeyDuplicatedError, SessionRevokedError, InputUserDeactivatedError),
    ) or "USER_DEACTIVATED" in str(exc).upper()
