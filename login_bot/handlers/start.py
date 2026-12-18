"""
Redesigned Start & Membership Gate handler for Login Bot.
"""

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from db.models import create_user, get_all_user_sessions
from login_bot.utils.keyboards import get_login_welcome_keyboard
from shared.utils import escape_markdown, safe_reply
from config import CHANNEL_USERNAME


async def build_login_welcome(user) -> str:
    """Build personalized Login Bot home screen text."""
    accounts = await get_all_user_sessions(user.id)
    acc_count = len(accounts) if accounts else 0
    first_name = escape_markdown(user.first_name or "there")
    status = f"🟢 `{acc_count}` account(s) connected" if acc_count > 0 else "⚪ No accounts connected yet"

    return (
        "🔐 *Spinify Login Portal*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Hi *{first_name}*, connect your Telegram account securely.\n\n"
        f"• *Status:* {status}\n\n"
        "*How it works:*\n"
        "1. Enter your phone number with country code\n"
        "2. Verify with OTP (and 2FA if enabled)\n\n"
        "🔒 Encrypted session · Disconnect anytime"
    )


async def _send_membership_prompt(update: Update, missing_targets: list[str]):
    missing_mentions = ", ".join(missing_targets)
    text = (
        "⚠️ *Membership Required*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Please join: {missing_mentions}\n\n"
        "Once joined, tap *Joined ✅* below:"
    )
    buttons = []
    missing_lower = [t.lower() for t in missing_targets]
    if CHANNEL_USERNAME:
        ch = CHANNEL_USERNAME.lstrip("@")
        if f"@{ch}".lower() in missing_lower:
            buttons.append([InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{ch}")])
    if "@spinifysupport" in missing_lower:
        buttons.append([InlineKeyboardButton("💬 Join Support Group", url="https://t.me/SpinifySupport")])
    if not buttons:
        ch = (CHANNEL_USERNAME or "SpinifyAdsBot").lstrip("@")
        buttons.append([InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{ch}")])
        buttons.append([InlineKeyboardButton("💬 Join Support Group", url="https://t.me/SpinifySupport")])
    buttons.append([InlineKeyboardButton("Joined ✅", callback_data="check_channel_join")])
    await safe_reply(update, text, reply_markup=InlineKeyboardMarkup(buttons))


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
    await safe_reply(update, text, reply_markup=get_login_welcome_keyboard())


async def check_channel_join_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Verify membership inline without requiring user to retype /start."""
    query = update.callback_query
    user = update.effective_user
    from shared.decorators import get_missing_channels
    missing_targets = await get_missing_channels(context.bot, user.id)
    if not missing_targets:
        try:
            await query.answer("✅ Verified!", show_alert=True)
        except Exception:
            pass
        await create_user(user.id)
        text = await build_login_welcome(user)
        await safe_reply(update, text, reply_markup=get_login_welcome_keyboard())
    else:
        try:
            await query.answer(f"❌ Join {', '.join(missing_targets)} first.", show_alert=True)
        except Exception:
            pass
