"""
Start and Home handler for Main Bot — minimal, fast, message-editing SaaS welcome screen.
"""

import asyncio
from telegram import Update
from telegram.ext import ContextTypes

from db.models import create_user, get_plan, get_all_user_sessions, get_user_groups
from main_bot.utils.keyboards import get_welcome_keyboard
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    format_forwarding_badge,
    escape_markdown,
)
from core.config import OWNER_ID
from shared.decorators import require_channel_join


async def build_welcome_text(user) -> tuple[str, bool]:
    """Build concise personalized SaaS welcome card. Returns (text, is_owner)."""
    first_name = escape_markdown(user.first_name or "there")
    user_id = user.id

    plan, sessions, groups = await asyncio.gather(
        get_plan(user_id),
        get_all_user_sessions(user_id),
        get_user_groups(user_id),
    )

    plan_state = get_plan_state(user_id, plan)
    acc_count = len(sessions) if sessions else 0
    has_connected = any(s.get("connected") for s in sessions) if sessions else False
    total_groups = len(groups) if groups else 0
    active_groups = len([g for g in groups if g.get("enabled", True)]) if groups else 0
    fwd_badge = format_forwarding_badge(has_connected, active_groups, total_groups)

    text = (
        f"⚡ *Spinify Ads* — Control Panel\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Hi *{first_name}*, welcome back.\n\n"
        f"• *Plan:* {plan_state['badge']} ({plan_state['time_left']})\n"
        f"• *Status:* {fwd_badge}\n"
        f"• *Accounts:* `{acc_count}` connected\n"
        f"• *Groups:* `{active_groups}/{total_groups}` active\n\n"
        f"Choose a section below:"
    )
    return text, (user_id == OWNER_ID)


@require_channel_join
async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command and deep links."""
    user = update.effective_user
    args = context.args or []

    await create_user(user.id)
    from models.user import update_user_profile
    await update_user_profile(user.id, user.username, user.first_name, user.last_name)

    if args and args[0] == "connected":
        from main_bot.handlers.dashboard import show_dashboard
        await show_dashboard(update, context)
        return

    welcome_text, is_owner = await build_welcome_text(user)
    keyboard = get_welcome_keyboard(is_owner=is_owner)
    await render_screen(update, welcome_text, reply_markup=keyboard)


@require_channel_join
async def home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle Home button — edits existing message cleanly without flicker."""
    query = update.callback_query
    await safe_answer(query)
    context.user_data.pop("waiting_for", None)

    user = update.effective_user
    from models.user import update_user_profile
    await update_user_profile(user.id, user.username, user.first_name, user.last_name)

    welcome_text, is_owner = await build_welcome_text(user)
    keyboard = get_welcome_keyboard(is_owner=is_owner)
    await render_screen(update, welcome_text, reply_markup=keyboard)


async def check_channel_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle verification callback after joining required channels."""
    query = update.callback_query
    user_id = update.effective_user.id

    from shared.decorators import get_missing_channels
    missing_targets = await get_missing_channels(context.bot, user_id)

    if not missing_targets:
        await safe_answer(query, "✅ Verified! Welcome.", show_alert=True)
        await home_callback(update, context)
    else:
        missing_mentions = ", ".join(missing_targets)
        await safe_answer(
            query,
            f"❌ Please join {missing_mentions} first, then tap Joined again.",
            show_alert=True,
        )
