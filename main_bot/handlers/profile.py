"""
Redesigned Profile handler for Main Bot.
"""

from telegram import Update
from telegram.ext import ContextTypes

from db.models import get_user_profile_data
from main_bot.utils.keyboards import get_profile_keyboard
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    format_relative_time,
    escape_markdown,
)


async def profile_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Display clean user profile summary."""
    query = update.callback_query
    await safe_answer(query)

    user = update.effective_user
    user_id = user.id
    full_name = escape_markdown(f"{user.first_name or 'User'} {user.last_name or ''}".strip())
    username = escape_markdown(f"@{user.username}" if user.username else "Not set")

    data = await get_user_profile_data(user_id)
    plan_state = get_plan_state(user_id, data.get("plan"))
    config = data.get("config") or {}

    copy_s = "ON" if (plan_state["is_premium"] and config.get("copy_mode")) else "OFF"
    shuffle_s = "ON" if (plan_state["is_premium"] and config.get("shuffle_mode")) else "OFF"
    resp_s = "ON" if config.get("auto_reply_enabled") else "OFF"

    text = (
        "👤 *Your Profile*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Name:* {full_name}\n"
        f"• *Username:* {username}\n"
        f"• *User ID:* `{user_id}`\n\n"
        f"💎 *Plan:* {plan_state['badge']} ({plan_state['time_left']})\n"
        f"📱 *Accounts:* `{len(data.get('sessions', []))}` connected\n"
        f"👥 *Groups:* `{data.get('enabled_groups', 0)}/{data.get('total_groups', 0)}` active\n\n"
        "📊 *Lifetime Stats*\n"
        f"• *Total Sent:* `{data.get('total_sent', 0)}`\n"
        f"• *Success Rate:* `{data.get('success_rate', 0)}%`\n"
        f"• *Last Active:* {format_relative_time(data.get('last_active'))}\n\n"
        f"⚙️ Copy `{copy_s}` · Shuffle `{shuffle_s}` · Reply `{resp_s}`"
    )
    await render_screen(update, text, reply_markup=get_profile_keyboard())
