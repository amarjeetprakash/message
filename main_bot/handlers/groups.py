"""
Group Management handler for Main Bot.
Full button-driven parity with multi-account selection and inline result polling.
"""

import io
import asyncio
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from config import MAX_GROUPS_PER_USER
from db.models import get_user_groups, get_all_user_sessions, get_plan
from models.group import (
    remove_group,
    toggle_group,
    pause_user_groups,
    resume_user_groups,
    clear_user_groups,
)
from models.bot_action import enqueue_bot_action
from main_bot.utils.keyboards import (
    get_groups_menu_keyboard,
    get_groups_list_keyboard,
    get_group_detail_keyboard,
    get_folder_menu_keyboard,
    get_confirm_keyboard,
    get_cancel_keyboard,
    get_back_home_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    get_active_phone,
    build_account_switcher_row,
    wait_and_render_action,
    escape_markdown,
)

# Conversation states
WAITING_GROUP_URL = 10
WAITING_IMPORT_URLS = 11
WAITING_FOLDER_TARGET = 12
WAITING_GROUP_SEARCH = 13

GROUPS_PER_PAGE = 8


def _filter_groups(groups: list, filter_type: str) -> list:
    if filter_type == "active":
        return [g for g in groups if g.get("enabled", True)]
    if filter_type == "paused":
        return [g for g in groups if not g.get("enabled", True)]
    if filter_type == "failing":
        return [g for g in groups if g.get("first_fail_at") or g.get("fail_reason")]
    return groups


async def groups_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show Group Management hub with real-time counts and account switcher."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    context.user_data.pop("waiting_for", None)

    groups, plan, sessions = await asyncio.gather(
        get_user_groups(user_id),
        get_plan(user_id),
        get_all_user_sessions(user_id),
    )
    active_phone = get_active_phone(context, sessions)
    total = len(groups)
    active = len([g for g in groups if g.get("enabled", True)])
    paused = total - active
    failing = len([g for g in groups if g.get("first_fail_at") or g.get("fail_reason")])
    is_premium = get_plan_state(user_id, plan)["is_premium"]

    acc_line = f"• *Target Account:* `{escape_markdown(active_phone)}`\n" if active_phone else ""
    conn_note = "" if sessions else "\n\n⚠️ _Connect an account first to add or join groups._"
    text = (
        "👥 *Group Management*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{acc_line}"
        f"• *Total:* `{total}` / `{MAX_GROUPS_PER_USER}`\n"
        f"• *Active:* `🟢 {active}` · *Paused:* `⏸ {paused}`\n"
        f"• *Failing:* `⚠️ {failing}`"
        f"{conn_note}\n\n"
        "Choose an action below:"
    )
    kb = get_groups_menu_keyboard(active_count=active, paused_count=paused, is_premium=is_premium)
    rows = list(kb.inline_keyboard)
    rows.insert(1, [InlineKeyboardButton("🔍 Search Groups", callback_data="grp_search_init")])
    switcher = build_account_switcher_row(sessions, active_phone, "groups")
    if switcher:
        rows.insert(0, switcher)
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def groups_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Browse groups with filtering and pagination."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)

    data = (query.data or "grp_list:all:0").split(":")
    filter_type = data[1] if len(data) > 1 and data[1] in ("all", "active", "paused", "failing") else "all"
    try:
        page = max(0, int(data[2])) if len(data) > 2 else 0
    except ValueError:
        page = 0

    all_groups = await get_user_groups(user_id)
    filtered = _filter_groups(all_groups, filter_type)
    total = len(filtered)
    total_pages = max(1, (total + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE)
    page = min(page, total_pages - 1)
    chunk = filtered[page * GROUPS_PER_PAGE : (page + 1) * GROUPS_PER_PAGE]

    label = filter_type.title()
    text = (
        f"📋 *Groups — {label}* (`{total}`)\n━━━━━━━━━━━━━━━━━━\n"
        + ("Tap any group to pause, resume, or remove it:" if chunk else "⚪ No groups match this filter.")
    )
    await render_screen(
        update,
        text,
        reply_markup=get_groups_list_keyboard(chunk, filter_type, page, total_pages),
    )


async def group_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "").split(":")
    filter_type = parts[1] if len(parts) > 1 else "all"
    try:
        page = int(parts[2]) if len(parts) > 2 else 0
        abs_idx = int(parts[3]) if len(parts) > 3 else 0
    except ValueError:
        await safe_answer(query, "Invalid group selection.", show_alert=True)
        return

    all_groups = await get_user_groups(user_id)
    filtered = _filter_groups(all_groups, filter_type)
    if not (0 <= abs_idx < len(filtered)):
        await safe_answer(query, "Group list updated — refreshing.", show_alert=True)
        await groups_list_callback(update, context)
        return

    await safe_answer(query)
    await _render_group_detail(update, filtered[abs_idx], filter_type, page)


async def _render_group_detail(update: Update, group: dict, filter_type: str, page: int):
    chat_id = group.get("chat_id")
    title = escape_markdown(group.get("chat_title") or "Group")
    enabled = bool(group.get("enabled", True))
    phone = escape_markdown(str(group.get("account_phone") or "Any"))
    reason = escape_markdown(str(group.get("pause_reason") or group.get("fail_reason") or ""))
    members = group.get("member_count") or 0
    topic_id = group.get("topic_id")

    status = "🟢 Active" if enabled else ("⚠️ Failing" if group.get("first_fail_at") else "⏸ Paused")
    lines = [
        f"👥 *{title}*",
        "━━━━━━━━━━━━━━━━━━",
        f"• *Status:* {status}",
        f"• *Chat ID:* `{chat_id}`",
        f"• *Account:* `{phone}`",
    ]
    if members:
        lines.append(f"• *Members:* `{members}`")
    if topic_id:
        lines.append(f"• *Topic ID:* `{topic_id}`")
    if reason:
        lines.append(f"• *Note:* _{reason[:120]}_")

    await render_screen(
        update,
        "\n".join(lines),
        reply_markup=get_group_detail_keyboard(chat_id, enabled, filter_type, page),
    )


async def group_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "").split(":")
    try:
        chat_id = int(parts[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid group ID.", show_alert=True)
        return
    filter_type = parts[2] if len(parts) > 2 else "all"
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0

    groups = await get_user_groups(user_id)
    group = next((g for g in groups if g.get("chat_id") == chat_id), None)
    if not group:
        await safe_answer(query, "Group not found.", show_alert=True)
        return

    new_enabled = not bool(group.get("enabled", True))
    await toggle_group(user_id, chat_id, enabled=new_enabled, reason=None if new_enabled else "Paused via Bot")
    group["enabled"] = new_enabled
    if new_enabled:
        group["pause_reason"] = None
    await safe_answer(query, "▶️ Group resumed." if new_enabled else "⏸ Group paused.")
    await _render_group_detail(update, group, filter_type, page)


async def group_remove_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = (query.data or "").split(":")
    if len(parts) < 2:
        await safe_answer(query, "Invalid request.", show_alert=True)
        return
    chat_id = parts[1]
    filter_type = parts[2] if len(parts) > 2 else "all"
    page = parts[3] if len(parts) > 3 else "0"
    await safe_answer(query)
    await render_screen(
        update,
        f"🗑 *Remove Group?*\n━━━━━━━━━━━━━━━━━━\nRemove chat `{chat_id}` from your target list?",
        reply_markup=get_confirm_keyboard(
            confirm_cb=f"grp_rm_x:{chat_id}:{filter_type}:{page}",
            cancel_cb=f"grp_list:{filter_type}:{page}",
            confirm_label="✅ Remove",
            cancel_label="❌ Cancel",
        ),
    )


async def group_remove_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "").split(":")
    try:
        chat_id = int(parts[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid group ID.", show_alert=True)
        return
    filter_type = parts[2] if len(parts) > 2 else "all"
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0

    await remove_group(user_id, chat_id)
    await safe_answer(query, "🗑 Group removed.", show_alert=True)
    all_groups = await get_user_groups(user_id)
    filtered = _filter_groups(all_groups, filter_type)
    total_pages = max(1, (len(filtered) + GROUPS_PER_PAGE - 1) // GROUPS_PER_PAGE)
    page = min(page, total_pages - 1)
    chunk = filtered[page * GROUPS_PER_PAGE : (page + 1) * GROUPS_PER_PAGE]
    await render_screen(
        update,
        f"📋 *Groups — {filter_type.title()}* (`{len(filtered)}`)\n━━━━━━━━━━━━━━━━━━\n"
        + ("Tap any group to manage it:" if chunk else "⚪ No groups left in this view."),
        reply_markup=get_groups_list_keyboard(chunk, filter_type, page, total_pages),
    )


async def groups_pause_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    count = await pause_user_groups(update.effective_user.id)
    await safe_answer(query, f"⏸ Paused {count} active group(s).", show_alert=True)
    await groups_menu_callback(update, context)


async def groups_resume_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    count = await resume_user_groups(update.effective_user.id)
    await safe_answer(query, f"▶️ Resumed {count} group(s).", show_alert=True)
    await groups_menu_callback(update, context)


async def groups_rmpaused_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to remove paused groups in bulk.", show_alert=True)
        return
    paused = len([g for g in await get_user_groups(user_id) if not g.get("enabled", True)])
    if paused == 0:
        await safe_answer(query, "⚪ No paused groups to remove.", show_alert=True)
        return
    await safe_answer(query)
    await render_screen(
        update,
        f"🗑 *Remove Paused Groups?*\n━━━━━━━━━━━━━━━━━━\nDelete all *{paused}* paused group(s)?",
        reply_markup=get_confirm_keyboard("grp_rmpaused_x", "groups_menu", "✅ Delete Paused", "❌ Cancel"),
    )


async def groups_rmpaused_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium required.", show_alert=True)
        return
    removed = 0
    for g in await get_user_groups(user_id):
        if not g.get("enabled", True):
            await remove_group(user_id, g["chat_id"])
            removed += 1
    await safe_answer(query, f"🗑 Removed {removed} paused group(s).", show_alert=True)
    await groups_menu_callback(update, context)


async def groups_clear_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    groups = await get_user_groups(update.effective_user.id)
    if not groups:
        await safe_answer(query, "⚪ No groups to clear.", show_alert=True)
        return
    await safe_answer(query)
    await render_screen(
        update,
        f"⚠️ *Clear All Groups?*\n━━━━━━━━━━━━━━━━━━\nRemove all *{len(groups)}* target group(s)?\n\nThis cannot be undone.",
        reply_markup=get_confirm_keyboard("grp_clear_x", "groups_menu", "✅ Wipe All Groups", "❌ Cancel"),
    )


async def groups_clear_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    removed = await clear_user_groups(update.effective_user.id)
    await safe_answer(query, f"🗑 Cleared {removed} group(s).", show_alert=True)
    await groups_menu_callback(update, context)


async def groups_export_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    groups = await get_user_groups(user_id)
    if not groups:
        await safe_answer(query, "⚪ No groups to export.", show_alert=True)
        return

    await safe_answer(query, "📤 Generating export file...")
    lines = [f"# Spinify Ads — Target Groups Export ({datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')})", ""]
    for i, g in enumerate(groups, 1):
        status = "ACTIVE" if g.get("enabled", True) else "PAUSED"
        lines.append(f"{i}. [{status}] {g.get('chat_title') or 'Group'} | id={g.get('chat_id')} | account={g.get('account_phone') or 'any'}")

    bio = io.BytesIO("\n".join(lines).encode("utf-8"))
    bio.name = f"spinify_groups_{datetime.utcnow().strftime('%Y%m%d')}.txt"
    await context.bot.send_document(
        chat_id=user_id,
        document=bio,
        caption=f"📤 Exported *{len(groups)}* target group(s).",
        parse_mode="Markdown",
    )


async def clean_groups_live_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "clean_groups", phone=phone)
    await safe_answer(query, "🔍 Running live group cleanup…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Live Group Cleanup", back_cb="groups_menu", phone=phone
    )


# ── GUIDED ADD GROUP / IMPORT / FOLDER FLOWS ────────────────────────────────

async def group_add_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    data = query.data or ""
    back_cb = "groups_menu"

    if data.startswith("grp_add_acc:"):
        try:
            idx = int(data.split(":", 1)[1])
        except (ValueError, IndexError):
            await safe_answer(query, "⚠️ Invalid account.", show_alert=True)
            return ConversationHandler.END
        if not (0 <= idx < len(sessions)) or not sessions[idx].get("connected"):
            await safe_answer(query, "⚠️ This account is not connected. Connect it via Login Bot first.", show_alert=True)
            return ConversationHandler.END
        phone = sessions[idx]["phone"]
        back_cb = f"manage_acc_i:{idx}"
        context.user_data["add_group_target_phone"] = phone
        context.user_data["add_group_back_cb"] = back_cb
    else:
        phone = get_active_phone(context, sessions)
        context.user_data.pop("add_group_target_phone", None)
        context.user_data.pop("add_group_back_cb", None)

    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    text = (
        "➕ *Add Target Group*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Account:* `{escape_markdown(phone)}`\n\n"
        "Send a group link, `@username`, invite link, or `t.me/addlist/...` link:\n"
        "`https://t.me/examplegroup`\n"
        "`@examplegroup`"
    )
    await render_screen(update, text, reply_markup=get_cancel_keyboard(back_cb))
    return WAITING_GROUP_URL


async def receive_group_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    raw = (update.message.text or "").strip() if update.message else ""
    back_cb = context.user_data.get("add_group_back_cb") or "groups_menu"
    if not raw or raw.startswith("/"):
        await update.message.reply_text("❌ Please send a valid group URL or `@username`.", parse_mode="Markdown", reply_markup=get_cancel_keyboard(back_cb))
        return WAITING_GROUP_URL

    sessions = await get_all_user_sessions(user_id)
    target_phone = context.user_data.pop("add_group_target_phone", None)
    context.user_data.pop("add_group_back_cb", None)

    if target_phone:
        # Strict server-side check: only allow if this specific account is still connected
        matched = next((s for s in sessions if s.get("phone") == target_phone and s.get("connected")), None)
        if not matched:
            await update.message.reply_text(
                f"⚠️ Account `{escape_markdown(target_phone)}` is no longer connected. Reconnect it via Login Bot first.",
                parse_mode="Markdown",
                reply_markup=get_back_home_keyboard("accounts_list"),
            )
            return ConversationHandler.END
        phone = target_phone
    else:
        phone = get_active_phone(context, sessions)

    if not phone:
        await update.message.reply_text("⚠️ No connected account found.", reply_markup=get_back_home_keyboard(back_cb))
        return ConversationHandler.END

    act = await enqueue_bot_action(user_id, "addgroup", phone=phone, payload={"target": raw})
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Add Target Group", back_cb=back_cb, phone=phone, reply_mode=True
    )
    return ConversationHandler.END


async def group_import_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    sessions = await get_all_user_sessions(update.effective_user.id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    await render_screen(
        update,
        f"📥 *Bulk Import Groups*\n━━━━━━━━━━━━━━━━━━\n• *Account:* `{escape_markdown(phone)}`\n\nPaste multiple group links or `@usernames` separated by spaces or new lines:",
        reply_markup=get_cancel_keyboard("groups_menu"),
    )
    return WAITING_IMPORT_URLS


async def receive_import_urls(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    raw = (update.message.text or "").strip() if update.message else ""
    if not raw or len(raw) < 3:
        await update.message.reply_text("❌ Paste at least one group link or `@username`.", parse_mode="Markdown", reply_markup=get_cancel_keyboard("groups_menu"))
        return WAITING_IMPORT_URLS

    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await update.message.reply_text("⚠️ No connected account found.", reply_markup=get_back_home_keyboard("groups_menu"))
        return ConversationHandler.END

    act = await enqueue_bot_action(user_id, "import_groups", phone=phone, payload={"raw": raw[:3500]})
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Bulk Group Import", back_cb="groups_menu", phone=phone, reply_mode=True
    )
    return ConversationHandler.END


async def group_folder_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    sessions = await get_all_user_sessions(update.effective_user.id)
    phone = get_active_phone(context, sessions)
    acc_line = f"• *Account:* `{escape_markdown(phone)}`\n\n" if phone else ""
    await render_screen(
        update,
        f"📁 *Folders & Addlist*\n━━━━━━━━━━━━━━━━━━\n{acc_line}List your Telegram chat folders or import groups from a folder name / `t.me/addlist/...` link.",
        reply_markup=get_folder_menu_keyboard(),
    )


async def group_folders_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return
    act = await enqueue_bot_action(user_id, "list_folders", phone=phone)
    await safe_answer(query, "📋 Fetching folders…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Telegram Folders", back_cb="grp_folder_menu", phone=phone
    )


async def group_folder_add_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    sessions = await get_all_user_sessions(update.effective_user.id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    await render_screen(
        update,
        f"➕ *Join Folder / Addlist*\n━━━━━━━━━━━━━━━━━━\n• *Account:* `{escape_markdown(phone)}`\n\nSend your Telegram folder name or `https://t.me/addlist/...` link:",
        reply_markup=get_cancel_keyboard("grp_folder_menu"),
    )
    return WAITING_FOLDER_TARGET


async def receive_folder_target(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    target = (update.message.text or "").strip() if update.message else ""
    if not target:
        await update.message.reply_text("❌ Enter a folder name or addlist link.", reply_markup=get_cancel_keyboard("grp_folder_menu"))
        return WAITING_FOLDER_TARGET
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await update.message.reply_text("⚠️ No connected account found.", reply_markup=get_back_home_keyboard("grp_folder_menu"))
        return ConversationHandler.END

    act = await enqueue_bot_action(user_id, "addfolder", phone=phone, payload={"target": target[:200]})
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Folder Sync", back_cb="grp_folder_menu", phone=phone, reply_mode=True
    )
    return ConversationHandler.END


async def group_search_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "🔍 *Search Groups*\n━━━━━━━━━━━━━━━━━━\nSend part of a group title or numeric chat ID:",
        reply_markup=get_cancel_keyboard("groups_menu"),
    )
    return WAITING_GROUP_SEARCH


async def receive_group_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    q = (update.message.text or "").strip().lower() if update.message else ""
    if not q:
        await update.message.reply_text("❌ Enter a search term.", reply_markup=get_cancel_keyboard("groups_menu"))
        return WAITING_GROUP_SEARCH

    groups = await get_user_groups(user_id)
    matches = [
        g for g in groups
        if q in str(g.get("chat_title") or "").lower() or q in str(g.get("chat_id") or "")
    ]
    if not matches:
        await update.message.reply_text(
            f"⚪ No groups matched `{escape_markdown(q)}`.",
            parse_mode="Markdown",
            reply_markup=get_back_home_keyboard("groups_menu", "🔙 Groups"),
        )
        return ConversationHandler.END

    lines = [f"🔍 *Search Results* (`{len(matches)}`)", "━━━━━━━━━━━━━━━━━━"]
    for g in matches[:15]:
        ic = "🟢" if g.get("enabled", True) else ("⚠️" if g.get("first_fail_at") else "⏸")
        lines.append(f"• {ic} *{escape_markdown((g.get('chat_title') or 'Group')[:30])}* (`{g.get('chat_id')}`)")
    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("groups_menu", "🔙 Groups"),
    )
    return ConversationHandler.END
