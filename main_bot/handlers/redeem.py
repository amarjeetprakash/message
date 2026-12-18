"""
Redesigned Redeem Promo Code handler for Main Bot.
"""

from telegram import Update
from telegram.ext import ContextTypes, ConversationHandler

from db.models import redeem_code
from main_bot.utils.keyboards import get_cancel_keyboard, get_back_home_keyboard
from main_bot.utils.ui import safe_answer, render_screen

WAITING_CODE = 1


async def redeem_code_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start guided promo code redemption flow."""
    query = update.callback_query
    await safe_answer(query)
    text = (
        "🧾 *Redeem Promo Code*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Send your promo code below to activate or extend your plan.\n\n"
        "_Codes are case-insensitive and single-use._"
    )
    await render_screen(update, text, reply_markup=get_cancel_keyboard("my_plan"))
    context.user_data["waiting_for"] = "redeem_code"
    return WAITING_CODE


async def receive_redeem_code(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Validate and apply submitted promo code."""
    user_id = update.effective_user.id
    raw = (update.message.text or "").strip() if update.message else ""
    if not raw or len(raw) > 40:
        await update.message.reply_text(
            "❌ Please send a valid promo code.",
            reply_markup=get_cancel_keyboard("my_plan"),
        )
        return WAITING_CODE

    success, message = await redeem_code(user_id, raw)
    context.user_data.pop("waiting_for", None)
    await update.message.reply_text(
        message,
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard(back_cb="my_plan", back_label="💎 My Plan"),
    )
    return ConversationHandler.END


async def redeem_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /redeem <CODE> command."""
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text(
            "⚠️ *Usage:* `/redeem <CODE>`",
            parse_mode="Markdown",
            reply_markup=get_back_home_keyboard(back_cb="my_plan", back_label="💎 My Plan"),
        )
        return

    code = context.args[0].strip()
    success, message = await redeem_code(user_id, code)
    await update.message.reply_text(
        message,
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard(back_cb="my_plan", back_label="💎 My Plan"),
    )
