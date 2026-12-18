"""
Redesigned Phone Number input handler for Login Bot.
Fixes resource leak on cancel by disconnecting any active temporary Telethon client.
"""

import re
from telegram import Update
from telegram.ext import ContextTypes

from config import API_ID, API_HASH
from login_bot.utils.keyboards import (
    get_phone_input_keyboard,
    get_confirm_phone_keyboard,
    get_cancel_keyboard,
    get_api_input_keyboard,
)
from shared.utils import safe_reply


async def add_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start Step 1: phone input."""
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        pass

    context.user_data["api_id"] = API_ID
    context.user_data["api_hash"] = API_HASH
    context.user_data["state"] = "waiting_phone"

    text = (
        "📱 *Step 1 of 2 — Phone Number*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Send your Telegram phone number with country code.\n"
        "Example: `+91XXXXXXXXXX`"
    )
    await safe_reply(update, text, reply_markup=get_phone_input_keyboard())


async def receive_api_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy fallback for API ID input."""
    if context.user_data.get("state") != "waiting_api_id":
        return
    api_id_text = (update.message.text or "").strip()
    if not api_id_text.isdigit():
        await update.message.reply_text(
            "❌ API ID must be numeric. Try again:",
            reply_markup=get_api_input_keyboard(),
        )
        return
    context.user_data["api_id"] = int(api_id_text)
    context.user_data["state"] = "waiting_api_hash"
    await update.message.reply_text(
        "🔑 Enter your *API Hash* from my.telegram.org:",
        parse_mode="Markdown",
        reply_markup=get_api_input_keyboard(),
    )


async def receive_api_hash(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy fallback for API Hash input."""
    if context.user_data.get("state") != "waiting_api_hash":
        return
    api_hash = (update.message.text or "").strip()
    if len(api_hash) < 10:
        await update.message.reply_text(
            "❌ Invalid API Hash. Please try again:",
            reply_markup=get_api_input_keyboard(),
        )
        return
    context.user_data["api_hash"] = api_hash
    context.user_data["state"] = "waiting_phone"
    await update.message.reply_text(
        "📱 Enter your phone number with country code (e.g. `+91XXXXXXXXXX`):",
        parse_mode="Markdown",
        reply_markup=get_phone_input_keyboard(),
    )


async def receive_phone_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Validate and confirm phone number."""
    if context.user_data.get("state") != "waiting_phone":
        return

    raw = (update.message.text or "").strip()
    phone = re.sub(r"[\s\-\(\)]", "", raw)
    if not phone.startswith("+"):
        phone = "+" + phone

    if not re.match(r"^\+\d{10,15}$", phone):
        await update.message.reply_text(
            "❌ *Invalid Format*\nSend a valid phone number with country code (e.g. `+91XXXXXXXXXX`).",
            parse_mode="Markdown",
            reply_markup=get_phone_input_keyboard(),
        )
        return

    if not context.user_data.get("api_id") or not context.user_data.get("api_hash"):
        context.user_data["api_id"] = API_ID
        context.user_data["api_hash"] = API_HASH

    context.user_data["phone"] = phone
    context.user_data["state"] = "confirm_phone"

    text = (
        "✅ *Confirm Phone Number*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Phone:* `{phone}`\n\n"
        "Send verification OTP code now?"
    )
    await update.message.reply_text(
        text,
        parse_mode="Markdown",
        reply_markup=get_confirm_phone_keyboard(),
    )


async def edit_phone_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Return to phone input step."""
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        pass
    context.user_data["state"] = "waiting_phone"
    text = (
        "📱 *Step 1 of 2 — Edit Phone Number*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Send your phone number with country code:\n"
        "Example: `+91XXXXXXXXXX`"
    )
    await safe_reply(update, text, reply_markup=get_phone_input_keyboard())


async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cancel login and safely disconnect any active temporary Telethon client."""
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        await query.answer()
    except Exception:
        pass

    # Clean up live Telethon login client if present
    from login_bot.handlers.otp import _login_clients
    login_data = _login_clients.pop(user_id, None)
    if login_data:
        client = login_data.get("client")
        if client:
            try:
                if client.is_connected():
                    await client.disconnect()
            except Exception:
                pass

    context.user_data.clear()
    text = (
        "❌ *Login Cancelled*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "No changes were saved. You can start again anytime."
    )
    await safe_reply(update, text, reply_markup=get_cancel_keyboard())
