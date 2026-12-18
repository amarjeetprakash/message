"""
Redesigned Subscription & Plans handler for Main Bot.
"""

from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from db.models import get_plan
from models.v2_features import get_user_payment_history
from main_bot.utils.keyboards import get_plan_keyboard, get_back_home_keyboard
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    format_expiry,
    make_progress_bar,
    escape_markdown,
)
from config import PLAN_PRICES, PLAN_DURATIONS, PAYMENT_UPI_ID, SUPPORT_HANDLE


async def my_plan_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show user's subscription status and upgrade options."""
    query = update.callback_query
    await safe_answer(query)

    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    state = get_plan_state(user_id, plan)

    if state["is_owner"]:
        status_block = (
            "• *Status:* 👑 Owner / Lifetime\n"
            "• *Access:* All premium features unlocked"
        )
    elif state["is_premium"]:
        raw_tier = (plan.get("plan_type") or "month").replace("paid_", "").lower()
        max_days = PLAN_DURATIONS.get(raw_tier, 30 if raw_tier != "free_trial" else 2)
        bar = make_progress_bar(state["days_left"], max_days, length=10)
        status_block = (
            f"• *Status:* {state['badge']} ({state['label']})\n"
            f"• *Remaining:* `{state['time_left']}`\n"
            f"• *Expires:* {format_expiry(state['expires_at'])}\n"
            f"`{bar}`"
        )
    else:
        expired_note = (
            f"\n• *Last Expired:* {format_expiry(state['expires_at'], short=True)}"
            if state["expires_at"]
            else ""
        )
        status_block = (
            "• *Status:* ⚪ Free Tier\n"
            "• *Limits:* 20m fixed interval · Sequential mode"
            f"{expired_note}"
        )

    text = (
        "💎 *Subscription & Plans*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{status_block}\n\n"
        "*Premium Unlocks:*\n"
        "• Custom interval (15m+) & delay gaps\n"
        "• All 5 send modes + Shuffle + Copy Mode\n"
        "• Custom DM Auto-Responder message\n"
        "• Live Health Check, Test Send & Bulk Rm Paused\n"
        "• No promo PFP/bio branding requirement\n\n"
        "*Choose a plan or redeem a code:*"
    )
    kb = get_plan_keyboard()
    rows = list(kb.inline_keyboard)
    rows.insert(-1, [InlineKeyboardButton("📜 Subscription History", callback_data="my_plan_hist")])
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def my_plan_history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display user's recorded subscription/payment history."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    records = await get_user_payment_history(user_id, limit=10)
    lines = ["📜 *Subscription History*", "━━━━━━━━━━━━━━━━━━"]
    if not records:
        lines.append("\n⚪ No recorded payment or grant history yet.")
    else:
        for r in records:
            dt = r["created_at"].strftime("%d %b %y") if r.get("created_at") else ""
            amt = f"₹{r['amount_inr']:.0f}" if r.get("amount_inr") else "Grant"
            lines.append(f"• `{escape_markdown(r.get('plan_type', '').upper())}` ({r.get('days', 0)}d) · {amt} · _{r.get('status', '')}_ · {dt}")
    await render_screen(update, "\n".join(lines), reply_markup=get_back_home_keyboard("my_plan", "💎 Plans"))


async def buy_plan_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show UPI payment instructions for selected plan tier."""
    query = update.callback_query
    parts = (query.data or "").split(":")
    plan_type = parts[1] if len(parts) > 1 else ""
    if plan_type not in PLAN_PRICES:
        await safe_answer(query, "❌ Invalid plan selected.", show_alert=True)
        return

    await safe_answer(query)
    price = PLAN_PRICES[plan_type]
    days = PLAN_DURATIONS.get(plan_type, 30)
    user_id = update.effective_user.id

    text = (
        f"💳 *Upgrade — {plan_type.upper()}*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Price:* `₹{price}`\n"
        f"• *Validity:* `{days} days`\n\n"
        "*How to Activate:*\n"
        f"1. Pay `₹{price}` via UPI to `{PAYMENT_UPI_ID}`\n"
        f"2. Send the screenshot to {SUPPORT_HANDLE}\n"
        f"3. Include your User ID: `{user_id}`\n\n"
        "_Usually activated within 30 minutes of verification._"
    )
    await render_screen(update, text, reply_markup=get_back_home_keyboard(back_cb="my_plan", back_label="💎 Plans"))
