"""
Redesigned Dashboard handler for Main Bot.
Real-time overview hub with consistent navigation and quick actions.
"""

import html
import asyncio
from telegram import Update, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from db.models import (
    get_all_user_sessions,
    get_plan,
    get_user_groups,
    get_multi_account_stats,
    get_global_settings,
)
from models.user import get_user_config, update_user_config
from models.group import clean_unusable_groups, pause_user_groups, resume_user_groups
from config import MIN_INTERVAL_MINUTES, GROUP_GAP_SECONDS, MESSAGE_GAP_SECONDS, OWNER_ID
from main_bot.utils.keyboards import (
    get_dashboard_keyboard,
    get_add_account_keyboard,
    get_manage_gaps_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    get_active_phone,
    build_account_switcher_row,
    format_relative_time,
    format_forwarding_badge,
    mask_phone_number,
    escape_markdown,
)


async def show_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Render clean executive HTML SaaS dashboard."""
    user_id = update.effective_user.id
    user_name = html.escape(update.effective_user.first_name or "User")

    sessions, plan, config, groups, global_settings = await asyncio.gather(
        get_all_user_sessions(user_id),
        get_plan(user_id),
        get_user_config(user_id),
        get_user_groups(user_id),
        get_global_settings(),
    )

    phones = [s.get("phone") for s in sessions if s.get("phone")]
    all_stats = await get_multi_account_stats(user_id, phones) if phones else {}

    plan_state = get_plan_state(user_id, plan)
    is_premium = plan_state["is_premium"]

    has_connected = any(s.get("connected") for s in sessions) if sessions else False
    total_groups = len(groups)
    active_groups = len([g for g in groups if g.get("enabled", True)])
    paused_groups = total_groups - active_groups
    failing_groups = len([g for g in groups if g.get("first_fail_at")])
    all_paused = total_groups > 0 and active_groups == 0

    total_sent = 0
    today_sent = 0
    today_success = 0
    account_lines = []
    for s in sessions:
        phone = s.get("phone", "Unknown")
        icon = "🟢" if s.get("connected") else "🔴"
        st = all_stats.get(phone, {})
        sends = st.get("total_sent", 0)
        rate = st.get("success_rate", 0)
        total_sent += sends
        today_sent += st.get("today_sent", 0)
        today_success += st.get("today_success", 0)
        last_active = format_relative_time(st.get("last_active"))
        health = s.get("health_score")
        health_str = f" · {health}%" if isinstance(health, (int, float)) else ""
        disp_phone = html.escape(mask_phone_number(phone, mask=bool(config.get("mask_phones", True))))
        account_lines.append(
            f"{icon} <code>{disp_phone}</code>{health_str}\n"
            f"   <i>{sends} sent · {rate}% · {html.escape(last_active)}</i>"
        )

    accounts_block = "\n".join(account_lines[:6]) if account_lines else "<i>No accounts connected yet.</i>"
    if len(account_lines) > 6:
        accounts_block += f"\n<i>+{len(account_lines) - 6} more — open Accounts</i>"

    today_rate = round((today_success / today_sent) * 100, 1) if today_sent > 0 else 0
    plan_line = (
        "Owner · Lifetime"
        if plan_state["is_owner"]
        else (f"Premium · {plan_state['time_left']} left" if is_premium else "Free Plan")
    )
    status_line = (
        "🟢 Active" if (has_connected and active_groups > 0)
        else ("⏸ Paused" if (has_connected and total_groups > 0)
              else ("🟡 No Groups" if has_connected else "⚪ No Account"))
    )
    night_force = html.escape((global_settings.get("night_mode_force") or "auto").upper())

    interval = config.get("interval_min", MIN_INTERVAL_MINUTES) if is_premium else 20
    send_mode = html.escape((config.get("send_mode") or "sequential").title() if is_premium else "Sequential")
    group_gap = int(config.get("group_gap") or GROUP_GAP_SECONDS)
    msg_gap = int(config.get("message_gap") or MESSAGE_GAP_SECONDS)
    copy_str = "ON" if (is_premium and config.get("copy_mode")) else "OFF"
    shuffle_str = "ON" if (is_premium and config.get("shuffle_mode")) else "OFF"
    resp_str = "ON" if config.get("auto_reply_enabled") else "OFF"
    fail_note = f" · {failing_groups} failing" if failing_groups else ""

    text = (
        f"<b>Dashboard</b> · {user_name}\n\n"
        f"<blockquote>"
        f"<b>Plan</b>      {html.escape(plan_line)}\n"
        f"<b>Status</b>    {status_line} · Night <code>{night_force}</code>\n"
        f"<b>Groups</b>    <code>{active_groups}</code> active · <code>{paused_groups}</code> paused{fail_note}\n"
        f"<b>24h</b>       <code>{today_success}/{today_sent}</code> ({today_rate}%) · Lifetime <code>{total_sent}</code>"
        f"</blockquote>\n\n"
        f"<b>Accounts ({len(sessions)})</b>\n{accounts_block}\n\n"
        f"<b>Configuration</b>\n"
        f"<code>{interval}m</code> · {send_mode} · Gaps <code>{group_gap}s / {msg_gap}s</code>\n"
        f"Copy <code>{copy_str}</code> · Shuffle <code>{shuffle_str}</code> · Reply <code>{resp_str}</code>"
    )

    keyboard = get_dashboard_keyboard(
        is_premium=is_premium,
        has_connected=has_connected,
        all_paused=all_paused,
    )
    active_phone = get_active_phone(context, sessions)
    switcher = build_account_switcher_row(sessions, active_phone, "dashboard")
    if switcher:
        keyboard = InlineKeyboardMarkup([switcher, *keyboard.inline_keyboard])
    await render_screen(update, text, reply_markup=keyboard, parse_mode="HTML")


async def dashboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle Dashboard button callback."""
    await safe_answer(update.callback_query)
    await show_dashboard(update, context)


async def dashboard_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /dashboard command."""
    await show_dashboard(update, context)


async def add_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show connect account instructions pointing to Login Bot."""
    query = update.callback_query
    await safe_answer(query)
    text = (
        "➕ *Connect Telegram Account*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Link your account securely through Login Bot:\n\n"
        "1. Open Login Bot below\n"
        "2. Enter phone number with country code\n"
        "3. Confirm OTP (and 2FA if enabled)\n\n"
        "🔒 Encrypted session · Disconnect anytime"
    )
    await render_screen(update, text, reply_markup=get_add_account_keyboard())


async def toggle_send_mode_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cycle send mode safely (honors OWNER_ID and expires_at)."""
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to change send mode.", show_alert=True)
        return

    config = await get_user_config(user_id)
    current = config.get("send_mode", "sequential")
    rotation = ["sequential", "cycle", "rotate", "random", "smart"]
    next_mode = rotation[(rotation.index(current) + 1) % len(rotation)] if current in rotation else "sequential"

    await update_user_config(user_id, send_mode=next_mode)
    await safe_answer(query, f"🔄 Send Mode: {next_mode.title()}")
    await show_dashboard(update, context)


async def manage_gaps_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show delay gap configuration (view-only for Free users with upgrade CTA)."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)

    plan, config = await asyncio.gather(get_plan(user_id), get_user_config(user_id))
    is_premium = get_plan_state(user_id, plan)["is_premium"]
    group_gap = int(config.get("group_gap") or GROUP_GAP_SECONDS)
    msg_gap = int(config.get("message_gap") or MESSAGE_GAP_SECONDS)

    lock_note = "" if is_premium else "\n\n🔒 _Upgrade to Premium to customize delay gaps._"
    text = (
        "⏳ *Delay Gap Settings*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Group Gap:* `{group_gap}s` (wait between groups)\n"
        f"• *Message Gap:* `{msg_gap}s` (wait between ads)\n\n"
        "Lower gaps send faster; higher gaps are safer against FloodWait."
        f"{lock_note}"
    )
    await render_screen(update, text, reply_markup=get_manage_gaps_keyboard(group_gap, msg_gap, is_premium=is_premium))


async def set_gap_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Update delay gap preset (Premium enforced server-side)."""
    query = update.callback_query
    user_id = update.effective_user.id

    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to edit delay gaps.", show_alert=True)
        return

    parts = (query.data or "").split(":")
    if len(parts) == 3 and parts[2].isdigit():
        gap_type = parts[1]
        val = int(parts[2])
        if gap_type == "group" and 10 <= val <= 300:
            await update_user_config(user_id, group_gap=val)
            await safe_answer(query, f"✅ Group gap set to {val}s")
        elif gap_type == "msg" and 20 <= val <= 600:
            await update_user_config(user_id, message_gap=val)
            await safe_answer(query, f"✅ Message gap set to {val}s")
        else:
            await safe_answer(query, "❌ Value out of safe range.", show_alert=True)
    else:
        await safe_answer(query)

    await manage_gaps_callback(update, context)


async def clean_groups_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Clean DB-flagged unusable groups immediately."""
    query = update.callback_query
    user_id = update.effective_user.id
    purged_count, remaining_active = await clean_unusable_groups(user_id)
    await safe_answer(
        query,
        f"🧹 Cleaned {purged_count} unusable group(s). Active: {remaining_active}",
        show_alert=True,
    )
    # Refresh caller menu cleanly
    from main_bot.handlers.groups import groups_menu_callback
    await groups_menu_callback(update, context)


async def toggle_pause_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Toggle pause/resume across all user groups."""
    query = update.callback_query
    user_id = update.effective_user.id
    groups = await get_user_groups(user_id)
    if not groups:
        await safe_answer(query, "No groups added yet.", show_alert=True)
        return

    active_count = len([g for g in groups if g.get("enabled", True)])
    if active_count > 0:
        count = await pause_user_groups(user_id)
        await safe_answer(query, f"⏸ Paused {count} active group(s).", show_alert=True)
    else:
        count = await resume_user_groups(user_id)
        await safe_answer(query, f"▶️ Resumed {count} group(s).", show_alert=True)

    await show_dashboard(update, context)


# Legacy handlers kept wired for backward compatibility
async def groups_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from main_bot.handlers.groups import groups_list_callback as new_groups_list
    await new_groups_list(update, context)


async def saved_ads_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from main_bot.handlers.ads import ads_menu_callback
    await ads_menu_callback(update, context)
