"""
Redesigned Admin Subscription Management Panel for Main Bot.
Fixes broken mock query commands, replaces share URLs with real inline buttons,
and adds delete confirmation — strictly OWNER_ID authorized.
"""

import io
import csv
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from models.plan import (
    get_subscription_stats,
    query_subscriptions,
    extend_plan,
    reduce_plan,
    mark_plan_expired,
    delete_plan,
)
from db.models import get_all_user_sessions, get_user_groups
from main_bot.utils.keyboards import (
    get_subscription_menu_keyboard,
    get_subscription_list_keyboard,
    get_subscription_user_details_keyboard,
    get_admin_upgrade_keyboard,
    get_confirm_keyboard,
    get_cancel_keyboard,
)
from main_bot.utils.ui import safe_answer, render_screen, escape_markdown
from config import OWNER_ID

SUBS_PER_PAGE = 5
WAITING_CUSTOM_DAYS = 50


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


async def admin_sub_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    await safe_answer(query)

    stats = await get_subscription_stats()
    text = (
        "💳 *Subscription Management*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• Total Records: `{stats['total_subscribed']}`\n"
        f"• 🟢 Active: `{stats['active']}` · ⏳ Expiring (7d): `{stats['expiring_soon']}`\n"
        f"• 🔴 Expired: `{stats['expired']}` · 💎 Lifetime: `{stats['lifetime']}`\n\n"
        "Filter subscriptions or export CSV:"
    )
    await render_screen(update, text, reply_markup=get_subscription_menu_keyboard())


async def _render_sub_list(update: Update, filter_type: str, page: int):
    skip = page * SUBS_PER_PAGE
    total, results = await query_subscriptions(filter_type=filter_type, skip=skip, limit=SUBS_PER_PAGE)
    total_pages = max(1, (total + SUBS_PER_PAGE - 1) // SUBS_PER_PAGE)
    page = min(page, total_pages - 1)

    label = filter_type.upper().replace("_", " ")
    if not results:
        text = f"📋 *Subscriptions — {label}*\n━━━━━━━━━━━━━━━━━━\n⚪ No records found."
        await render_screen(update, text, reply_markup=get_subscription_list_keyboard(filter_type, page, total_pages))
        return

    lines = [
        f"📋 *Subscriptions — {label}* (`{total}`)",
        f"_Showing {skip + 1}–{min(skip + SUBS_PER_PAGE, total)}_",
        "━━━━━━━━━━━━━━━━━━",
    ]
    now = datetime.utcnow()
    for plan in results:
        uinfo = plan.get("user_info") or {}
        uid = plan["user_id"]
        fname = escape_markdown(uinfo.get("first_name") or "User")
        ptype = escape_markdown((plan.get("plan_type") or "premium").replace("_", " ").upper())
        exp = plan.get("expires_at") or now
        days_left = (exp - now).days
        if plan.get("status") == "expired" or days_left < 0:
            st = "🔴 EXP"
            d_str = "0d"
        elif days_left > 3000:
            st = "💎 LIFE"
            d_str = "∞"
        elif days_left <= 7:
            st = "🟡 SOON"
            d_str = f"{days_left}d"
        else:
            st = "🟢 ACT"
            d_str = f"{days_left}d"
        lines.append(f"• {st} *{fname}* (`{uid}`) — `{ptype}` · `{d_str}`")

    lines.append("\nTap a user below to manage their plan:")
    await render_screen(
        update,
        "\n".join(lines),
        reply_markup=get_subscription_list_keyboard(filter_type, page, total_pages, users=results),
    )


async def admin_sub_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    await safe_answer(query)
    parts = (query.data or "adm_sub_list:all:0").split(":")
    filter_type = parts[1] if len(parts) > 1 else "all"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0
    await _render_sub_list(update, filter_type, page)


async def admin_sub_user_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Open subscription details for a user directly from an inline button."""
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    await safe_answer(query)
    parts = (query.data or "").split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        await safe_answer(query, "Invalid user ID.", show_alert=True)
        return
    target_uid = int(parts[1])
    filter_type = parts[2] if len(parts) > 2 else "all"
    page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 0
    await display_subscription_user(update, context, target_uid, filter_type=filter_type, page=page)


async def admin_sub_tier_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    parts = (query.data or "").split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        return
    uid = int(parts[1])
    await safe_answer(query)
    await render_screen(
        update,
        f"⚡ *Set Tier for `{uid}`*\n━━━━━━━━━━━━━━━━━━\nSelect a tier to activate:",
        reply_markup=get_admin_upgrade_keyboard(uid),
    )


async def admin_sub_delete_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    parts = (query.data or "").split(":")
    uid = parts[1] if len(parts) > 1 else ""
    filter_type = parts[2] if len(parts) > 2 else "all"
    page = parts[3] if len(parts) > 3 else "0"
    await safe_answer(query)
    await render_screen(
        update,
        f"🗑 *Delete Subscription Record?*\n━━━━━━━━━━━━━━━━━━\nDelete plan record for user `{uid}`?",
        reply_markup=get_confirm_keyboard(
            f"adm_sub_act:{uid}:delete:0:{filter_type}:{page}",
            f"adm_sub_u:{uid}:{filter_type}:{page}",
            "✅ Delete",
            "❌ Cancel",
        ),
    )


async def admin_sub_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    parts = (query.data or "").split(":")
    if len(parts) < 4 or not parts[1].isdigit():
        await safe_answer(query, "Invalid action.", show_alert=True)
        return
    target_uid = int(parts[1])
    action = parts[2]
    value = int(parts[3]) if parts[3].isdigit() else 0
    filter_type = parts[4] if len(parts) > 4 else "all"
    page = int(parts[5]) if len(parts) > 5 and parts[5].isdigit() else 0

    if action == "extend":
        await extend_plan(target_uid, value)
        await safe_answer(query, f"✅ Extended +{value}d!")
    elif action == "reduce":
        await reduce_plan(target_uid, value)
        await safe_answer(query, f"✅ Reduced -{value}d!")
    elif action == "expire":
        await mark_plan_expired(target_uid)
        await safe_answer(query, "🛑 Marked expired!")
    elif action == "delete":
        await delete_plan(target_uid)
        await safe_answer(query, "🗑 Record deleted!")
        await _render_sub_list(update, filter_type, page)
        return
    else:
        await safe_answer(query, "Unknown action.", show_alert=True)
        return

    await display_subscription_user(update, context, target_uid, filter_type=filter_type, page=page)


async def display_subscription_user(update: Update, context: ContextTypes.DEFAULT_TYPE, target_uid: int, filter_type: str = "all", page: int = 0):
    _, results = await query_subscriptions(search_query=str(target_uid), limit=1)
    sessions = await get_all_user_sessions(target_uid)
    groups = await get_user_groups(target_uid)
    active_groups = len([g for g in groups if g.get("enabled", True)])
    usage_line = f"• *Sessions:* `{len(sessions)}` connected · *Groups:* `{active_groups}/{len(groups)}` active\n"

    if not results:
        text = (
            f"👤 *User `{target_uid}`*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{usage_line}"
            "⚪ No subscription record yet. Select a tier or grant custom days:"
        )
        rows = list(get_admin_upgrade_keyboard(target_uid).inline_keyboard)
        rows.insert(0, [InlineKeyboardButton("🎁 Grant Custom Days", callback_data=f"adm_sub_free:{target_uid}")])
        keyboard = InlineKeyboardMarkup(rows)
    else:
        plan = results[0]
        uinfo = plan.get("user_info") or {}
        uname = escape_markdown(uinfo.get("username") or "Not set")
        fname = escape_markdown(uinfo.get("first_name") or "Unknown")
        ptype = escape_markdown((plan.get("plan_type") or "premium").replace("_", " ").upper())
        now = datetime.utcnow()
        start_date = plan.get("started_at") or now
        expiry_date = plan.get("expires_at") or now
        days_left = (expiry_date - now).days

        if plan.get("status") == "expired" or days_left < 0:
            status = "🔴 Expired"
            d_str = "0"
        elif days_left > 3000:
            status = "💎 Lifetime"
            d_str = "∞"
        elif days_left <= 7:
            status = "🟡 Expiring Soon"
            d_str = str(days_left)
        else:
            status = "🟢 Active"
            d_str = str(days_left)

        text = (
            "🛠 *User & Subscription Controls*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• *Name:* {fname} (@{uname})\n"
            f"• *User ID:* `{target_uid}`\n"
            f"{usage_line}\n"
            f"• *Tier:* `{ptype}` · *Status:* {status}\n"
            f"• *Days Left:* `{d_str}`\n"
            f"• *Started:* {start_date.strftime('%d %b %Y')}\n"
            f"• *Expires:* {expiry_date.strftime('%d %b %Y, %H:%M UTC')}"
        )
        rows = list(get_subscription_user_details_keyboard(target_uid, filter_type=filter_type, page=page).inline_keyboard)
        rows.insert(-1, [InlineKeyboardButton("🎁 Grant Custom Days", callback_data=f"adm_sub_free:{target_uid}")])
        keyboard = InlineKeyboardMarkup(rows)

    await render_screen(update, text, reply_markup=keyboard)


async def admin_sub_free_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start guided custom-days grant (replaces /free <user_id> [days])."""
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return ConversationHandler.END
    parts = (query.data or "").split(":")
    if len(parts) < 2 or not parts[1].isdigit():
        await safe_answer(query, "Invalid user ID.", show_alert=True)
        return ConversationHandler.END
    target_uid = int(parts[1])
    context.user_data["free_grant_uid"] = target_uid
    await safe_answer(query)
    await render_screen(
        update,
        f"🎁 *Grant Custom Days*\n━━━━━━━━━━━━━━━━━━\nUser ID: `{target_uid}`\n\nSend the number of days to add (`1`–`3650`, e.g. `30` or `365`):",
        reply_markup=get_cancel_keyboard(f"adm_sub_u:{target_uid}:all:0"),
    )
    return WAITING_CUSTOM_DAYS


async def receive_custom_days(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Validate and apply custom-days grant."""
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    target_uid = context.user_data.get("free_grant_uid")
    raw = (update.message.text or "").strip() if update.message else ""
    if not target_uid:
        return ConversationHandler.END
    if not raw.isdigit() or not (1 <= int(raw) <= 3650):
        await update.message.reply_text(
            "❌ Enter a number between `1` and `3650`.",
            parse_mode="Markdown",
            reply_markup=get_cancel_keyboard(f"adm_sub_u:{target_uid}:all:0"),
        )
        return WAITING_CUSTOM_DAYS

    days = int(raw)
    context.user_data.pop("free_grant_uid", None)
    await extend_plan(target_uid, days)
    await update.message.reply_text(
        f"✅ Granted `{days}` day(s) of Premium access to `{target_uid}`.",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👤 View User", callback_data=f"adm_sub_u:{target_uid}:all:0")],
            [InlineKeyboardButton("🛠 Admin", callback_data="admin")],
        ]),
    )
    try:
        await context.bot.send_message(
            target_uid,
            f"🎉 You were granted *{days} days* of *Premium Access*!",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    return ConversationHandler.END


async def admin_sub_export_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await safe_answer(query, "⛔ Access denied", show_alert=True)
        return
    await safe_answer(query, "📥 Generating CSV…")

    total, results = await query_subscriptions(limit=100000)
    csv_file = io.StringIO()
    writer = csv.writer(csv_file)
    writer.writerow(["UserID", "Username", "FirstName", "LastName", "PlanType", "Status", "StartedAt", "ExpiresAt", "DaysLeft"])

    now = datetime.utcnow()
    for plan in results:
        uinfo = plan.get("user_info") or {}
        end = plan.get("expires_at")
        start = plan.get("started_at")
        days_left = max(-1, (end - now).days) if end else 0
        writer.writerow([
            plan.get("user_id", ""),
            uinfo.get("username", ""),
            uinfo.get("first_name", ""),
            uinfo.get("last_name", ""),
            plan.get("plan_type", "premium"),
            plan.get("status", ""),
            start.strftime("%Y-%m-%d %H:%M:%S") if start else "",
            end.strftime("%Y-%m-%d %H:%M:%S") if end else "",
            days_left,
        ])

    bio = io.BytesIO(csv_file.getvalue().encode("utf-8"))
    bio.name = f"spinify_subscriptions_{datetime.now().strftime('%Y%m%d')}.csv"
    await context.bot.send_document(
        chat_id=update.effective_user.id,
        document=bio,
        caption=f"📊 Exported `{total}` subscription record(s).",
        parse_mode="Markdown",
    )


# ── COMMAND HANDLERS (Fixed — no broken sync lambda mocks!) ─────────────────

async def cmd_all_subscriptions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied")
        return
    await admin_sub_menu_callback(update, context)


async def cmd_active_subscriptions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied")
        return
    await _render_sub_list(update, "active", 0)


async def cmd_expired_subscriptions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied")
        return
    await _render_sub_list(update, "expired", 0)


async def cmd_expiring_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied")
        return
    await _render_sub_list(update, "expiring_soon", 0)


async def cmd_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await update.message.reply_text("⛔ Access denied")
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("⚠️ *Usage:* `/subscription <User ID>`", parse_mode="Markdown")
        return
    await display_subscription_user(update, context, int(context.args[0]))
