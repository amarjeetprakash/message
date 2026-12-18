"""
Start & Membership Gate handler for Login Bot — clean executive Telegram HTML.
"""

import html
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from db.models import create_user, get_all_user_sessions
from login_bot.utils.keyboards import get_login_welcome_keyboard
from shared.utils import safe_reply
from config import CHANNEL_USERNAME


async def build_login_welcome(user) -> str:
    """Build executive HTML Login Bot welcome card."""
    accounts = await get_all_user_sessions(user.id)
    acc_count = len(accounts) if accounts else 0
    first_name = html.escape(user.first_name or "there")
    status = (
        f"🟢 <code>{acc_count}</code> account(s) connected"
        if acc_count > 0
        else "⚪ No accounts connected"
    )

    return (
        f"<b>Spinify Login Portal</b>\n"
        f"<i>Secure Account Authorization</i>\n\n"
        f"Hello, <b>{first_name}</b>.\n\n"
        f"<blockquote>"
        f"<b>Status</b>    {status}\n"
        f"<b>Security</b>  Encrypted session · Disconnect anytime"
        f"</blockquote>\n\n"
        f"<b>How it works</b>\n"
        f"1. Enter your phone number with country code\n"
        f"2. Verify with OTP code (and 2FA if enabled)"
    )


async def _send_membership_prompt(update: Update, missing_targets: list[str]):
    items = "\n".join(f"• {html.escape(t)}" for t in missing_targets)
    text = (
        f"<b>Channel Membership Required</b>\n\n"
        f"<blockquote>"
        f"To authorize your account on <b>Spinify Ads</b>, please join:\n{items}"
        f"</blockquote>\n\n"
        f"Tap <b>Verify Membership</b> once joined."
    )
    buttons = []
    missing_lower = [t.lower() for t in missing_targets]
    if CHANNEL_USERNAME:
        ch = CHANNEL_USERNAME.lstrip("@")
        if f"@{ch}".lower() in missing_lower:
            buttons.append([InlineKeyboardButton("Join Channel", url=f"https://t.me/{ch}")])
    if "@spinifysupport" in missing_lower:
        buttons.append([InlineKeyboardButton("Join Support Group", url="https://t.me/SpinifySupport")])
    if not buttons:
        ch = (CHANNEL_USERNAME or "SpinifyAdsBot").lstrip("@")
        buttons.append([InlineKeyboardButton("Join Channel", url=f"https://t.me/{ch}")])
        buttons.append([InlineKeyboardButton("Join Support Group", url="https://t.me/SpinifySupport")])
    buttons.append([InlineKeyboardButton("Verify Membership", callback_data="check_channel_join")])
    await safe_reply(update, text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode="HTML")


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command."""
    user = update.effective_user
    from shared.decorators import get_missing_channels
    missing_targets = await get_missing_channels(context.bot, user.id)
    if missing_targets:
        await _send_membership_prompt(update, missing_targets)
        return

    await create_user(user.id)
    text = await build_login_welcome(user)
    await safe_reply(update, text, reply_markup=get_login_welcome_keyboard(), parse_mode="HTML")


async def check_channel_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Verify membership inline without requiring user to retype /start."""
    query = update.callback_query
    user = update.effective_user
    from shared.decorators import get_missing_channels
    missing_targets = await get_missing_channels(context.bot, user.id)
    if not missing_targets:
        try:
            await query.answer("Verified!", show_alert=True)
        except Exception:
            pass
        await create_user(user.id)
        text = await build_login_welcome(user)
        await safe_reply(update, text, reply_markup=get_login_welcome_keyboard(), parse_mode="HTML")
    else:
        try:
            await query.answer(f"Join {', '.join(missing_targets)} first.", show_alert=True)
        except Exception:
            pass
