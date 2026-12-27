"""
Redesigned Account Management handler for Main Bot.
Supports multi-account active switcher, per-account pause/resume, worker restart,
custom/promo PFP upload, account groups preview & safe disconnect.
"""

import os
import asyncio
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from db.models import (
    get_all_user_sessions,
    get_session,
    disconnect_session,
    get_account_stats,
    get_user_groups,
    update_all_groups_status,
    get_plan,
)
from models.bot_action import enqueue_bot_action
from main_bot.utils.keyboards import (
    get_account_selection_keyboard,
    get_manage_account_keyboard,
    get_confirm_disconnect_keyboard,
    get_add_account_keyboard,
    get_cancel_keyboard,
    get_back_home_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    format_relative_time,
    get_plan_state,
    escape_markdown,
    wait_and_render_action,
    PFP_UPLOAD_DIR,
)

# Conversation state for custom PFP upload
WAITING_CUSTOM_PFP = 40

_TARGET_CALLBACKS = {
    "groups": "groups_menu",
    "ads": "ads_menu",
    "activity": "activity_menu",
    "dashboard": "dashboard",
}


def _format_date(dt: datetime) -> str:
    if not dt:
        return "Unknown"
    return dt.strftime("%d %b %Y, %H:%M UTC")


async def _resolve_session_by_idx(user_id: int, idx: int):
    sessions = await get_all_user_sessions(user_id)
    if 0 <= idx < len(sessions):
        return sessions[idx], sessions
    return None, sessions


# ── SHARED MULTI-ACCOUNT SWITCHER ───────────────────────────────────────────

async def pick_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show inline picker to switch active connected account for any menu."""
    query = update.callback_query
    user_id = update.effective_user.id
    target = (query.data or "pick_acc:dashboard").split(":", 1)[1]
    if target not in _TARGET_CALLBACKS:
        target = "dashboard"
    back_cb = _TARGET_CALLBACKS[target]

    sessions = await get_all_user_sessions(user_id)
    if not sessions:
        await safe_answer(query, "No connected accounts.", show_alert=True)
        return

    await safe_answer(query)
    selected = context.user_data.get("selected_phone")
    rows = []
    for idx, s in enumerate(sessions):
        phone = s.get("phone", "Unknown")
        mark = "✅ " if phone == selected else "📱 "
        rows.append([InlineKeyboardButton(f"{mark}{phone}", callback_data=f"sel_acc:{target}:{idx}")])
    rows.append([InlineKeyboardButton("🔙 Back", callback_data=back_cb), InlineKeyboardButton("🏠 Home", callback_data="home")])

    await render_screen(
        update,
        "📱 *Switch Active Account*\n━━━━━━━━━━━━━━━━━━\nChoose which account future actions will target:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def select_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Store selected active account and return to the calling menu."""
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "").split(":")
    target = parts[1] if len(parts) > 1 and parts[1] in _TARGET_CALLBACKS else "dashboard"
    try:
        idx = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        idx = 0

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    context.user_data["selected_phone"] = session["phone"]
    await safe_answer(query, f"✅ Active account: {session['phone']}")

    if target == "groups":
        from main_bot.handlers.groups import groups_menu_callback
        await groups_menu_callback(update, context)
    elif target == "ads":
        from main_bot.handlers.ads import ads_menu_callback
        await ads_menu_callback(update, context)
    elif target == "activity":
        from main_bot.handlers.activity import activity_menu_callback
        await activity_menu_callback(update, context)
    else:
        from main_bot.handlers.dashboard import show_dashboard
        await show_dashboard(update, context)


# ── ACCOUNT LIST & DETAIL ───────────────────────────────────────────────────

async def accounts_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, answer_query: bool = True):
    """Show all connected accounts."""
    query = update.callback_query
    if answer_query:
        await safe_answer(query)

    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)

    if not sessions:
        text = (
            "📱 *Account Manager*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "⚪ No Telegram accounts connected yet.\n\n"
            "Tap *Open Login Bot* to connect your first account securely."
        )
        await render_screen(update, text, reply_markup=get_add_account_keyboard())
        return

    text = (
        f"📱 *Account Manager ({len(sessions)})*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Select an account to view health, pause/resume groups, restart worker, update photo, or disconnect:"
    )
    await render_screen(update, text, reply_markup=get_account_selection_keyboard(sessions))


async def manage_account_index_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "❌ Invalid account selection.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "❌ Account no longer connected.", show_alert=True)
        await accounts_list_callback(update, context, answer_query=False)
        return

    await safe_answer(query)
    await _render_account_detail(update, user_id, session, idx)


async def manage_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Legacy callback handler using phone in callback_data."""
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "").split(":", 1)
    phone = parts[1] if len(parts) > 1 else ""

    sessions = await get_all_user_sessions(user_id)
    idx = next((i for i, s in enumerate(sessions) if s.get("phone") == phone), -1)
    if idx < 0:
        await safe_answer(query, "❌ Account not found.", show_alert=True)
        await accounts_list_callback(update, context, answer_query=False)
        return

    await safe_answer(query)
    await _render_account_detail(update, user_id, sessions[idx], idx)


async def _render_account_detail(update: Update, user_id: int, session: dict, idx: int):
    phone = session.get("phone", "Unknown")
    connected = bool(session.get("connected"))
    status_line = "🟢 Connected" if connected else "🔴 Disconnected"
    worker_status = escape_markdown(str(session.get("worker_status") or "Idle"))
    health = session.get("health_score", "—")
    errors = session.get("error_streak", 0)
    linked = _format_date(session.get("connected_at"))

    stats, groups, plan = await asyncio.gather(
        get_account_stats(user_id, phone),
        get_user_groups(user_id, phone=phone),
        get_plan(user_id),
    )

    total_groups = len(groups)
    active_groups = len([g for g in groups if g.get("enabled", True)])
    last_active = format_relative_time(stats.get("last_active"))
    plan_state = get_plan_state(user_id, plan)
    p_type = plan_state["plan_type"]
    is_paid = plan_state["is_owner"] or (
        plan_state["is_premium"] and not any(k in p_type for k in ("free", "trial"))
    )

    text = (
        f"📱 *Account* — `{escape_markdown(phone)}`\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• *Status:* {status_line}\n"
        f"• *Worker:* _{worker_status}_\n"
        f"• *Health:* `{health}%` · *Errors:* `{errors}`\n"
        f"• *Groups:* `{active_groups}/{total_groups}` active\n"
        f"• *Linked:* {linked}\n\n"
        f"📊 *Performance*\n"
        f"• Today: `{stats.get('today_success', 0)}/{stats.get('today_sent', 0)}` ({stats.get('today_rate', 0)}%)\n"
        f"• Lifetime: `{stats.get('total_sent', 0)}` sent ({stats.get('success_rate', 0)}%)\n"
        f"• Last Active: {last_active}"
    )
    kb = get_manage_account_keyboard(idx, has_active_groups=(active_groups > 0), is_paid=is_paid)
    rows = list(kb.inline_keyboard)
    # Only allow adding groups specifically to this account when it is connected
    if connected:
        rows.insert(0, [InlineKeyboardButton("➕ Add Group to This Account", callback_data=f"grp_add_acc:{idx}")])
    # Add Custom PFP upload button for paid users directly inside the bot
    if is_paid:
        insert_pos = 3 if connected else 2
        rows.insert(insert_pos, [InlineKeyboardButton("🖼 Upload Custom PFP", callback_data=f"acc_pfp_up:{idx}")])
    kb = InlineKeyboardMarkup(rows)

    await render_screen(update, text, reply_markup=kb)


async def account_pause_resume_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    action, idx_str = query.data.split(":", 1)
    try:
        idx = int(idx_str)
    except ValueError:
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    enable = (action == "acc_resume")
    await update_all_groups_status(user_id, enabled=enable, account_phone=session["phone"])
    await safe_answer(
        query,
        f"{'▶️ Resumed' if enable else '⏸ Paused'} all groups for {session['phone']}.",
        show_alert=True,
    )
    await _render_account_detail(update, user_id, session, idx)


async def account_restart_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "restart", phone=session["phone"])
    await safe_answer(query, "🔄 Restarting worker…")
    await wait_and_render_action(
        update,
        act["action_id"],
        user_id,
        title="Worker Restart",
        back_cb=f"manage_acc_i:{idx}",
        phone=session["phone"],
    )


async def account_pfp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Queue promo profile photo update for free-tier account."""
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "setpfp", phone=session["phone"])
    await safe_answer(query, "🖼 Updating profile photo…")
    await wait_and_render_action(
        update,
        act["action_id"],
        user_id,
        title="Update Promo PFP",
        back_cb=f"manage_acc_i:{idx}",
        phone=session["phone"],
    )


async def account_pfp_upload_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start guided custom profile photo upload directly in Main Bot."""
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    plan = await get_plan(user_id)
    ps = get_plan_state(user_id, plan)
    is_paid = ps["is_owner"] or (ps["is_premium"] and not any(k in ps["plan_type"] for k in ("free", "trial")))
    if not is_paid:
        await safe_answer(query, "⚠️ Custom profile photos are for Paid Premium accounts.", show_alert=True)
        return ConversationHandler.END

    context.user_data["pfp_target_idx"] = idx
    context.user_data["pfp_target_phone"] = session["phone"]
    await safe_answer(query)
    await render_screen(
        update,
        f"🖼 *Upload Custom Profile Photo*\n━━━━━━━━━━━━━━━━━━\nAccount: `{escape_markdown(session['phone'])}`\n\nSend the photo you want to set as this account's profile picture:",
        reply_markup=get_cancel_keyboard(f"manage_acc_i:{idx}"),
    )
    return WAITING_CUSTOM_PFP


async def receive_custom_pfp_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Download uploaded photo to user-scoped staging path and queue setpfp."""
    user_id = update.effective_user.id
    phone = context.user_data.pop("pfp_target_phone", None)
    idx = context.user_data.pop("pfp_target_idx", 0)
    if not phone or not update.message or not update.message.photo:
        await update.message.reply_text("❌ Please send a valid photo.", reply_markup=get_cancel_keyboard("accounts_list"))
        return WAITING_CUSTOM_PFP

    os.makedirs(PFP_UPLOAD_DIR, exist_ok=True)
    tg_file = await update.message.photo[-1].get_file()
    local_path = os.path.join(PFP_UPLOAD_DIR, f"{user_id}_{tg_file.file_unique_id}.jpg")
    await tg_file.download_to_drive(custom_path=local_path)

    act = await enqueue_bot_action(user_id, "setpfp", phone=phone, payload={"photo_path": local_path})
    await wait_and_render_action(
        update,
        act["action_id"],
        user_id,
        title="Custom Profile Photo",
        back_cb=f"manage_acc_i:{idx}",
        phone=phone,
        reply_mode=True,
    )
    return ConversationHandler.END


async def account_groups_shortcut_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    await safe_answer(query)
    phone = session["phone"]
    groups = await get_user_groups(user_id, phone=phone)
    lines = [f"👥 *Groups for `{escape_markdown(phone)}`*", "━━━━━━━━━━━━━━━━━━"]
    if not groups:
        lines.append("\n⚪ No groups assigned to this account.")
    else:
        for i, g in enumerate(groups[:25], 1):
            icon = "🟢" if g.get("enabled", True) else ("⚠️" if g.get("first_fail_at") else "⏸")
            lines.append(f"{i}. {icon} {escape_markdown((g.get('chat_title') or 'Group')[:32])}")
        if len(groups) > 25:
            lines.append(f"\n_+{len(groups) - 25} more — open Browse Groups_")
    await render_screen(update, "\n".join(lines), reply_markup=get_back_home_keyboard(back_cb=f"manage_acc_i:{idx}"))


async def disconnect_account_index_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return

    await safe_answer(query)
    phone = escape_markdown(session["phone"])
    text = (
        "⚠️ *Confirm Disconnect*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Disconnect `{phone}`?\n\n"
        "• Forwarding stops immediately\n"
        "• Session is marked disconnected\n"
        "• Reconnecting requires OTP via Login Bot"
    )
    await render_screen(update, text, reply_markup=get_confirm_disconnect_keyboard(str(idx), is_index=True))


async def confirm_disconnect_index_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    try:
        idx = int(query.data.split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid account.", show_alert=True)
        return

    session, _ = await _resolve_session_by_idx(user_id, idx)
    if not session:
        await safe_answer(query, "Account already disconnected.", show_alert=True)
        await accounts_list_callback(update, context, answer_query=False)
        return

    phone = session["phone"]
    await disconnect_session(user_id, phone)
    if context.user_data.get("selected_phone") == phone:
        context.user_data.pop("selected_phone", None)
    await safe_answer(query, f"✅ Disconnected {phone}", show_alert=True)
    text = (
        "✅ *Account Disconnected*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"`{escape_markdown(phone)}` has been disconnected and forwarding stopped."
    )
    await render_screen(update, text, reply_markup=get_back_home_keyboard(back_cb="accounts_list", back_label="📱 Accounts"))


async def disconnect_account_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    phone = (query.data or "").split(":", 1)[1] if ":" in (query.data or "") else ""
    session = await get_session(user_id, phone)
    if not session:
        await safe_answer(query, "Account not found.", show_alert=True)
        return
    await safe_answer(query)
    await render_screen(
        update,
        f"⚠️ *Confirm Disconnect*\n━━━━━━━━━━━━━━━━━━\nDisconnect `{escape_markdown(phone)}`?",
        reply_markup=get_confirm_disconnect_keyboard(phone, is_index=False),
    )


async def confirm_disconnect_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    phone = (query.data or "").split(":", 1)[1] if ":" in (query.data or "") else ""
    await disconnect_session(user_id, phone)
    if context.user_data.get("selected_phone") == phone:
        context.user_data.pop("selected_phone", None)
    await safe_answer(query, "✅ Account disconnected", show_alert=True)
    await render_screen(
        update,
        f"✅ *Account Disconnected*\n━━━━━━━━━━━━━━━━━━\n`{escape_markdown(phone)}` has been disconnected.",
        reply_markup=get_back_home_keyboard(back_cb="accounts_list", back_label="📱 Accounts"),
    )
