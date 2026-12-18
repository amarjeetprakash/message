"""
Shared UI & formatting utilities for Main Bot (SaaS control panel aesthetic).
"""

import os
import time
import asyncio
import datetime
from typing import Tuple, Optional, List
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest

from config import OWNER_ID, MIN_INTERVAL_MINUTES, MAX_GROUPS_PER_USER, GROUP_GAP_SECONDS, MESSAGE_GAP_SECONDS
from shared.utils import escape_markdown, safe_reply, make_progress_bar

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AD_MEDIA_DIR = os.path.join(_BASE_DIR, "data", "ad_media")
PFP_UPLOAD_DIR = os.path.join(_BASE_DIR, "data", "pfp_uploads")

SUPPORTED_TIMEZONES = [
    ("Asia/Kolkata", "IST (UTC+5:30)"),
    ("UTC", "UTC (+0:00)"),
    ("Asia/Dubai", "GST (UTC+4:00)"),
    ("Europe/London", "GMT/BST"),
    ("America/New_York", "EST/EDT"),
]

# Centralized plan feature limits (single source of truth for UI & backend checks)
PLAN_LIMITS = {
    "free": {
        "fixed_interval_min": 20,
        "min_interval_min": 20,
        "max_groups": MAX_GROUPS_PER_USER,
        "custom_gaps": False,
        "shuffle": False,
        "copy_mode": False,
        "send_modes": ("sequential",),
        "custom_responder": False,
        "bulk_rm_paused": False,
        "live_health_check": False,
        "analytics_days": (1,),
        "default_group_gap": GROUP_GAP_SECONDS,
        "default_message_gap": MESSAGE_GAP_SECONDS,
    },
    "premium": {
        "fixed_interval_min": None,
        "min_interval_min": MIN_INTERVAL_MINUTES,
        "max_groups": MAX_GROUPS_PER_USER,
        "custom_gaps": True,
        "shuffle": True,
        "copy_mode": True,
        "send_modes": ("sequential", "cycle", "rotate", "random", "smart"),
        "custom_responder": True,
        "bulk_rm_paused": True,
        "live_health_check": True,
        "analytics_days": (1, 7, 30),
        "default_group_gap": GROUP_GAP_SECONDS,
        "default_message_gap": MESSAGE_GAP_SECONDS,
    },
}


def get_plan_limits(is_premium: bool) -> dict:
    return PLAN_LIMITS["premium" if is_premium else "free"]


def mask_phone_number(phone: Optional[str], mask: bool = True) -> str:
    """Mask middle digits of a phone number for privacy in UI and logs."""
    if not phone:
        return "Unknown"
    s = str(phone)
    if not mask or len(s) <= 6:
        return s
    prefix = s[:3] if s.startswith("+") else s[:2]
    suffix = s[-4:]
    return f"{prefix}{'•' * max(2, len(s) - len(prefix) - len(suffix))}{suffix}"


# Lightweight per-(user, action) debounce guard against duplicate rapid clicks
_click_timestamps: dict[tuple[int, str], float] = {}


def allow_action_click(user_id: int, action_key: str, cooldown_s: float = 1.5) -> bool:
    """Return True if action is allowed; False if clicked again within cooldown_s."""
    now = time.monotonic()
    key = (user_id, action_key)
    last = _click_timestamps.get(key, 0.0)
    if now - last < cooldown_s:
        return False
    _click_timestamps[key] = now
    if len(_click_timestamps) > 5000:
        cutoff = now - 60.0
        for k, ts in list(_click_timestamps.items()):
            if ts < cutoff:
                _click_timestamps.pop(k, None)
    return True


def get_active_phone(context, sessions: List[dict]) -> Optional[str]:
    """Return the user's currently selected connected phone (or first connected session)."""
    if not sessions:
        return None
    valid_phones = [s.get("phone") for s in sessions if s.get("phone")]
    if not valid_phones:
        return None
    selected = context.user_data.get("selected_phone") if context and context.user_data is not None else None
    if selected in valid_phones:
        return selected
    if context and context.user_data is not None:
        context.user_data["selected_phone"] = valid_phones[0]
    return valid_phones[0]


def build_account_switcher_row(sessions: List[dict], active_phone: Optional[str], return_target: str):
    """Return an inline button row to switch active account when multiple accounts exist."""
    if not sessions or len(sessions) <= 1:
        return None
    short = active_phone or "Select"
    return [InlineKeyboardButton(f"📱 Active: {short} (Switch)", callback_data=f"pick_acc:{return_target}")]


def resolve_safe_staged_path(raw_path: Optional[str], user_id: int, base_dir: str) -> Optional[str]:
    """Validate that a staged file path stays inside base_dir and belongs to user_id."""
    if not raw_path:
        return None
    try:
        real_base = os.path.realpath(base_dir)
        real_target = os.path.realpath(raw_path)
        if not real_target.startswith(real_base + os.sep):
            return None
        fname = os.path.basename(real_target)
        if not fname.startswith(f"{user_id}_"):
            return None
        return real_target
    except Exception:
        return None


def cleanup_staged_file(raw_path: Optional[str], user_id: int, base_dir: str):
    """Safely delete a user-owned staged temp file if it exists."""
    safe_path = resolve_safe_staged_path(raw_path, user_id, base_dir)
    if safe_path and os.path.exists(safe_path):
        try:
            os.remove(safe_path)
        except Exception:
            pass


async def wait_and_render_action(
    update: Update,
    action_id: str,
    user_id: int,
    title: str,
    back_cb: str,
    phone: Optional[str] = None,
    timeout_s: float = 6.0,
    reply_mode: bool = False,
):
    """
    Briefly poll a newly queued bot_action so users see the completed result
    immediately inside Main Bot when the worker/listener is online.
    Falls back to a live status card with Refresh Status if still running.
    """
    from models.bot_action import get_user_action
    from main_bot.utils.keyboards import get_action_status_keyboard

    act = None
    elapsed = 0.0
    step = 0.75
    while elapsed < timeout_s:
        act = await get_user_action(user_id, action_id)
        if act and act.get("status") in ("completed", "failed"):
            break
        await asyncio.sleep(step)
        elapsed += step

    if not act:
        act = {"action_id": action_id, "status": "pending", "result": None}

    status = act.get("status", "pending")
    icon = format_action_status_icon(status)
    result = act.get("result")
    acc_line = f"• *Account:* `{escape_markdown(phone)}`\n" if phone else ""

    if status in ("completed", "failed"):
        body = escape_markdown(str(result or ("Done." if status == "completed" else "Action failed.")))
        text = (
            f"{icon} *{escape_markdown(title)}*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"{acc_line}"
            f"• *Status:* *{status.upper()}*\n\n"
            f"{body}"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 Back", callback_data=back_cb), InlineKeyboardButton("🏠 Home", callback_data="home")],
        ])
    else:
        text = (
            f"⏳ *{escape_markdown(title)}*\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"{acc_line}"
            f"• *Action ID:* `{action_id}`\n"
            f"• *Status:* *{status.upper()}*\n\n"
            "_Still processing on your connected session — tap Refresh Status to check the result._"
        )
        kb = get_action_status_keyboard(action_id, back_cb=back_cb)

    if reply_mode and update.message:
        await update.message.reply_text(text, parse_mode="Markdown", reply_markup=kb)
    else:
        await render_screen(update, text, reply_markup=kb)


async def safe_answer(query, text: Optional[str] = None, show_alert: bool = False):
    """Safely answer a callback query, ignoring expired/already-answered errors."""
    if not query:
        return
    try:
        if text is not None:
            await query.answer(text=text, show_alert=show_alert)
        else:
            await query.answer()
    except BadRequest:
        pass
    except Exception:
        pass


async def render_screen(
    update: Update,
    text: str,
    reply_markup=None,
    parse_mode: str = "Markdown",
    disable_web_page_preview: bool = True,
):
    """Consistent screen renderer that prefers editing the current message."""
    safe_text = truncate_text(text, limit=4000)
    await safe_reply(
        update,
        safe_text,
        reply_markup=reply_markup,
        parse_mode=parse_mode,
        disable_web_page_preview=disable_web_page_preview,
    )


def truncate_text(text: str, limit: int = 3900) -> str:
    """Truncate text safely under Telegram's 4096-character limit."""
    if len(text) <= limit:
        return text
    return text[: limit - 25].rstrip() + "\n\n_…truncated for display_"


def format_relative_time(dt: Optional[datetime.datetime]) -> str:
    """Format a UTC datetime as 'Just now', '5m ago', '2h ago', '3d ago'."""
    if not dt:
        return "Never"
    now = datetime.datetime.utcnow()
    seconds = max(0, (now - dt).total_seconds())
    if seconds < 60:
        return "Just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


def format_expiry(dt: Optional[datetime.datetime], short: bool = False) -> str:
    """Format expiry date cleanly."""
    if not dt:
        return "N/A"
    return dt.strftime("%d %b %y" if short else "%d %b %Y, %H:%M UTC")


def get_plan_state(user_id: int, plan: Optional[dict]) -> dict:
    """
    Single consistent source of truth for plan badge, active status, and remaining time.
    Always honors OWNER_ID and verifies expires_at > utcnow().
    """
    now = datetime.datetime.utcnow()
    if user_id == OWNER_ID:
        return {
            "is_premium": True,
            "is_owner": True,
            "badge": "👑 OWNER",
            "label": "Lifetime Developer Access",
            "time_left": "∞",
            "days_left": 9999,
            "hours_left": 0,
            "plan_type": "owner",
            "expires_at": None,
        }

    expires_at = plan.get("expires_at") if plan else None
    is_active = bool(
        plan
        and plan.get("status") == "active"
        and expires_at
        and expires_at > now
    )
    if is_active:
        total_seconds = max(0, int((expires_at - now).total_seconds()))
        days_left = total_seconds // 86400
        hours_left = (total_seconds % 86400) // 3600
        p_type = (plan.get("plan_type") or "premium").lower()
        if days_left > 3000:
            time_left = "Lifetime"
            badge = "💎 LIFETIME"
        elif days_left > 0:
            time_left = f"{days_left}d {hours_left}h"
            badge = "🎁 TRIAL" if p_type == "free_trial" else "💎 PREMIUM"
        else:
            time_left = f"{hours_left}h"
            badge = "🎁 TRIAL" if p_type == "free_trial" else "💎 PREMIUM"

        label = p_type.replace("_", " ").title()
        return {
            "is_premium": True,
            "is_owner": False,
            "badge": badge,
            "label": label,
            "time_left": time_left,
            "days_left": days_left,
            "hours_left": hours_left,
            "plan_type": p_type,
            "expires_at": expires_at,
        }

    return {
        "is_premium": False,
        "is_owner": False,
        "badge": "⚪ FREE",
        "label": "Free Tier",
        "time_left": "—",
        "days_left": 0,
        "hours_left": 0,
        "plan_type": "free",
        "expires_at": expires_at,
    }


def format_action_status_icon(status: str) -> str:
    return {
        "pending": "⏳",
        "processing": "🔄",
        "completed": "✅",
        "failed": "❌",
    }.get(status, "•")


def format_forwarding_badge(has_connected: bool, active_groups: int, total_groups: int) -> str:
    if not has_connected:
        return "🔴 No Account"
    if total_groups == 0:
        return "🟡 No Groups"
    if active_groups == 0:
        return "⏸ Paused"
    return "🟢 Active"


def build_clean_divider() -> str:
    return "━━━━━━━━━━━━━━━━━━"


__all__ = [
    "safe_answer",
    "render_screen",
    "truncate_text",
    "format_relative_time",
    "format_expiry",
    "get_plan_state",
    "format_action_status_icon",
    "format_forwarding_badge",
    "build_clean_divider",
    "escape_markdown",
    "make_progress_bar",
]
