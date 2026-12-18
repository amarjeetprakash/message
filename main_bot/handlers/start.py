"""
Start and Home handler for Main Bot — executive Telegram HTML welcome card
with the user's profile photo (PFP) and balanced 2-column grid keyboard.
"""

import html
import asyncio
import logging
from typing import Optional
from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from db.models import create_user, get_plan, get_all_user_sessions, get_user_groups
from main_bot.utils.keyboards import get_welcome_keyboard
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
)
from config import OWNER_ID
from shared.decorators import require_channel_join

logger = logging.getLogger(__name__)


async def get_user_profile_photo(bot, user_id: int) -> Optional[str]:
    """Fetch the user's latest Telegram profile photo file_id, if available."""
    try:
        photos = await bot.get_user_profile_photos(user_id=user_id, limit=1)
        if photos and photos.total_count > 0 and photos.photos:
            return photos.photos[0][-1].file_id
    except Exception as e:
        logger.debug(f"Could not fetch profile photo for {user_id}: {e}")
    return None


def _clean_plan_line(plan_state: dict) -> str:
    if plan_state["is_owner"]:
        return "Owner · Lifetime"
    if plan_state["is_premium"]:
        tl = plan_state.get("time_left") or ""
        return f"Premium · {tl} left" if tl and tl != "—" else "Premium"
    return "Free Plan"


def _clean_status_line(has_connected: bool, active_groups: int, total_groups: int) -> str:
    if not has_connected:
        return "⚪ No Account Connected"
    if total_groups == 0:
        return "🟡 Ready — No Groups"
    if active_groups == 0:
        return "⏸ Paused"
    return "🟢 Active"


async def build_welcome_text(user) -> tuple[str, bool]:
    """Build executive HTML welcome card. Returns (html_text, is_owner)."""
    first_name = html.escape(user.first_name or "there")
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

    plan_line = html.escape(_clean_plan_line(plan_state))
    status_line = _clean_status_line(has_connected, active_groups, total_groups)

    text = (
        f"<b>Spinify Ads</b>\n"
        f"<i>Automated Telegram Campaign Console</i>\n\n"
        f"Welcome back, <b>{first_name}</b>.\n\n"
        f"<blockquote>"
        f"<b>Plan</b>        {plan_line}\n"
        f"<b>Status</b>      {status_line}\n"
        f"<b>Accounts</b>    <code>{acc_count}</code> connected\n"
        f"<b>Groups</b>      <code>{active_groups} / {total_groups}</code> active"
        f"</blockquote>\n\n"
        f"Select a workspace below:"
    )
    return text, (user_id == OWNER_ID)


async def _send_welcome_with_pfp(update: Update, context: ContextTypes.DEFAULT_TYPE, user):
    """Send or edit the welcome screen with the user's PFP whenever available."""
    welcome_text, is_owner = await build_welcome_text(user)
    keyboard = get_welcome_keyboard(is_owner=is_owner)
    photo_file_id = await get_user_profile_photo(context.bot, user.id)

    query = getattr(update, "callback_query", None)
    if photo_file_id:
        # If returning Home on an existing photo message, edit caption in place (no flicker)
        if query and query.message and getattr(query.message, "photo", None):
            try:
                await query.edit_message_caption(
                    caption=welcome_text,
                    parse_mode="HTML",
                    reply_markup=keyboard,
                )
                return
            except BadRequest as e:
                if "message is not modified" in str(e).lower():
                    return
        # Otherwise remove old text menu message (if callback) and send clean PFP welcome card
        if query and query.message:
            try:
                await query.message.delete()
            except Exception:
                pass
        try:
            await context.bot.send_photo(
                chat_id=update.effective_chat.id,
                photo=photo_file_id,
                caption=welcome_text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            return
        except Exception as e:
            logger.debug(f"Failed to send welcome photo for {user.id}: {e}")

    await render_screen(update, welcome_text, reply_markup=keyboard, parse_mode="HTML")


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

    await _send_welcome_with_pfp(update, context, user)


@require_channel_join
async def home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle Home button — renders PFP welcome card cleanly."""
    query = update.callback_query
    await safe_answer(query)
    context.user_data.pop("waiting_for", None)

    user = update.effective_user
    from models.user import update_user_profile
    await update_user_profile(user.id, user.username, user.first_name, user.last_name)

    await _send_welcome_with_pfp(update, context, user)


async def check_channel_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle verification callback after joining required channels."""
    query = update.callback_query
    user_id = update.effective_user.id

    from shared.decorators import get_missing_channels
    missing_targets = await get_missing_channels(context.bot, user_id)

    if not missing_targets:
        await safe_answer(query, "Verified! Welcome.", show_alert=True)
        await home_callback(update, context)
    else:
        missing_mentions = ", ".join(missing_targets)
        await safe_answer(
            query,
            f"Please join {missing_mentions} first, then tap Verify again.",
            show_alert=True,
        )
