"""
Admin Control Panel V2 extensions:
  - Financial Records (revenue summary, record payment, CSV export)
  - Support Ticket Management (filter, view, status update, reply + notify user)
  - Maintenance Mode toggle (global runtime control; OWNER_ID bypasses)
  - Administrative Audit Logs (paginated immutable trail)
All operations enforce OWNER_ID server-side.
"""

import io
import csv
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from config import OWNER_ID, PLAN_DURATIONS, PLAN_PRICES
from db.models import get_global_settings, update_global_settings, activate_plan
from models.v2_features import (
    get_revenue_summary,
    list_payment_records,
    record_payment,
    list_admin_tickets,
    get_ticket,
    update_ticket_status,
    add_ticket_reply,
    query_activity_events,
    log_activity_event,
)
from main_bot.utils.keyboards import get_cancel_keyboard, get_back_home_keyboard
from main_bot.utils.ui import safe_answer, render_screen, format_relative_time, escape_markdown

WAITING_TICKET_REPLY = 70
WAITING_PAY_INPUT = 71


def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


async def _deny(update: Update):
    if update.callback_query:
        await safe_answer(update.callback_query, "⛔ Access denied", show_alert=True)
    elif update.message:
        await update.message.reply_text("⛔ Access denied")


# ── FINANCIAL RECORDS ───────────────────────────────────────────────────────

async def admin_finance_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)

    rev = await get_revenue_summary()
    total_rec, recent = await list_payment_records(limit=5)
    lines = [
        "💰 *Financial Records*",
        "━━━━━━━━━━━━━━━━━━",
        f"• *24h Verified:* `₹{rev['total_24h']:.0f}` ({rev['count_24h']} tx)",
        f"• *30d Verified:* `₹{rev['total_30d']:.0f}` ({rev['count_30d']} tx)",
        f"• *All-Time:* `₹{rev['total_all']:.0f}` ({rev['count_all']} tx)",
        "",
        f"*Recent Records ({total_rec}):*",
    ]
    if not recent:
        lines.append("⚪ No payment records recorded yet.")
    else:
        for r in recent:
            lines.append(
                f"• `{r['record_id']}` · `{r['user_id']}` · `{r['plan_type'].upper()}` · `₹{r['amount_inr']:.0f}` · _{r['status']}_"
            )

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("➕ Record Payment", callback_data="adm_pay_new"),
            InlineKeyboardButton("📥 Export CSV", callback_data="adm_fin_exp"),
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="adm_finance"),
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
        ],
    ])
    await render_screen(update, "\n".join(lines), reply_markup=kb)


async def admin_payment_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return ConversationHandler.END
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "➕ *Record Verified Payment*\n━━━━━━━━━━━━━━━━━━\nSend details in one line:\n`<user_id> <tier> <amount_inr>`\nExample: `123456789 month 399`\n\nTiers: `trial`, `week`, `month`, `3month`, `6month`, `1year`",
        reply_markup=get_cancel_keyboard("adm_finance"),
    )
    return WAITING_PAY_INPUT


async def receive_payment_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    parts = ((update.message.text or "").strip()).split()
    if len(parts) < 2 or not parts[0].isdigit() or parts[1].lower() not in PLAN_DURATIONS:
        await update.message.reply_text(
            "❌ Format: `<user_id> <tier> [amount]`",
            parse_mode="Markdown",
            reply_markup=get_cancel_keyboard("adm_finance"),
        )
        return WAITING_PAY_INPUT

    uid = int(parts[0])
    tier = parts[1].lower()
    try:
        amount = float(parts[2]) if len(parts) > 2 else float(PLAN_PRICES.get(tier, 0))
    except ValueError:
        await update.message.reply_text("❌ Invalid amount.", reply_markup=get_cancel_keyboard("adm_finance"))
        return WAITING_PAY_INPUT

    days = PLAN_DURATIONS[tier]
    rec = await record_payment(uid, tier, amount, days, status="verified", recorded_by=update.effective_user.id)
    await activate_plan(uid, tier)
    await log_activity_event(
        "admin",
        f"Recorded payment {rec['record_id']} (₹{amount:.0f}, {tier}) for {uid}",
        user_id=uid,
        actor_id=update.effective_user.id,
        scope="admin",
    )
    await update.message.reply_text(
        f"✅ *Payment Recorded & Plan Activated*\n━━━━━━━━━━━━━━━━━━\n• ID: `{rec['record_id']}`\n• User: `{uid}`\n• Tier: `{tier.upper()}` ({days}d)\n• Amount: `₹{amount:.0f}`",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("adm_finance", "💰 Finance"),
    )
    try:
        await context.bot.send_message(uid, f"🎉 Payment verified! *{tier.upper()}* ({days}d) is now active.", parse_mode="Markdown")
    except Exception:
        pass
    return ConversationHandler.END


async def admin_finance_export_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query, "📥 Exporting CSV…")
    total, rows = await list_payment_records(limit=10000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["RecordID", "UserID", "PlanType", "Days", "AmountINR", "Status", "RecordedBy", "CreatedAt", "Note"])
    for r in rows:
        w.writerow([
            r.get("record_id"), r.get("user_id"), r.get("plan_type"), r.get("days"),
            r.get("amount_inr"), r.get("status"), r.get("recorded_by"),
            r["created_at"].strftime("%Y-%m-%d %H:%M:%S") if r.get("created_at") else "",
            r.get("note", ""),
        ])
    bio = io.BytesIO(buf.getvalue().encode("utf-8"))
    bio.name = f"spinify_finance_{datetime.utcnow().strftime('%Y%m%d')}.csv"
    await context.bot.send_document(chat_id=update.effective_user.id, document=bio, caption=f"💰 Exported `{total}` financial record(s).", parse_mode="Markdown")


# ── SUPPORT TICKETS MANAGEMENT ──────────────────────────────────────────────

async def admin_tickets_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    parts = (update.callback_query.data or "adm_tkts:open:0").split(":")
    status = parts[1] if len(parts) > 1 and parts[1] in ("open", "in_progress", "resolved", "all") else "open"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0

    total, tickets = await list_admin_tickets(status=status, skip=page * 6, limit=6)
    total_pages = max(1, (total + 5) // 6)
    rows = [[
        InlineKeyboardButton(f"{'• ' if status == 'open' else ''}Open", callback_data="adm_tkts:open:0"),
        InlineKeyboardButton(f"{'• ' if status == 'in_progress' else ''}Active", callback_data="adm_tkts:in_progress:0"),
        InlineKeyboardButton(f"{'• ' if status == 'resolved' else ''}Done", callback_data="adm_tkts:resolved:0"),
        InlineKeyboardButton(f"{'• ' if status == 'all' else ''}All", callback_data="adm_tkts:all:0"),
    ]]
    for t in tickets:
        rows.append([InlineKeyboardButton(f"{t['ticket_id']} ({t['user_id']}) — {t['subject'][:20]}", callback_data=f"adm_tkt_v:{t['ticket_id']}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"adm_tkts:{status}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"adm_tkts:{status}:{page+1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton("🔙 Admin", callback_data="admin"), InlineKeyboardButton("🏠 Home", callback_data="home")])

    await render_screen(
        update,
        f"🎫 *Support Tickets — {status.upper()}* (`{total}`)\n━━━━━━━━━━━━━━━━━━\n" + ("Select a ticket to view, update, or reply:" if tickets else "⚪ No matching tickets."),
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def admin_ticket_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    tkt_id = (update.callback_query.data or "").split(":")[1] if ":" in (update.callback_query.data or "") else ""
    tkt = await get_ticket(tkt_id)
    if not tkt:
        await safe_answer(update.callback_query, "Ticket not found.", show_alert=True)
        return
    await safe_answer(update.callback_query)

    replies = tkt.get("replies") or []
    rep_lines = [f"• *{r.get('role', '').title()}:* {escape_markdown(r.get('text', '')[:250])}" for r in replies[-4:]]
    rep_block = ("\n\n*Replies:*\n" + "\n".join(rep_lines)) if rep_lines else ""

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Reply to User", callback_data=f"adm_tkt_r:{tkt['ticket_id']}")],
        [
            InlineKeyboardButton("🟡 In Progress", callback_data=f"adm_tkt_s:{tkt['ticket_id']}:in_progress"),
            InlineKeyboardButton("✅ Resolved", callback_data=f"adm_tkt_s:{tkt['ticket_id']}:resolved"),
            InlineKeyboardButton("⚪ Close", callback_data=f"adm_tkt_s:{tkt['ticket_id']}:closed"),
        ],
        [InlineKeyboardButton("🔙 Tickets", callback_data="adm_tkts:open:0"), InlineKeyboardButton("🛠 Admin", callback_data="admin")],
    ])
    text = (
        f"🎫 *{tkt['ticket_id']}* — `{tkt['status'].upper()}`\n━━━━━━━━━━━━━━━━━━\n"
        f"• *User:* `{tkt['user_id']}` (@{escape_markdown(tkt.get('username') or 'none')})\n"
        f"• *Subject:* {escape_markdown(tkt['subject'])}\n"
        f"• *Updated:* {format_relative_time(tkt.get('updated_at'))}\n\n"
        f"{escape_markdown(tkt['message'][:700])}"
        f"{rep_block}"
    )
    await render_screen(update, text, reply_markup=kb)


async def admin_ticket_status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    parts = (update.callback_query.data or "").split(":")
    if len(parts) < 3:
        return
    tkt_id, new_status = parts[1], parts[2]
    await update_ticket_status(tkt_id, new_status)
    await log_activity_event("admin", f"Ticket {tkt_id} -> {new_status}", actor_id=update.effective_user.id, scope="admin")
    await safe_answer(update.callback_query, f"Status updated: {new_status}")
    # Refresh detail view
    update.callback_query.data = f"adm_tkt_v:{tkt_id}"
    await admin_ticket_view_callback(update, context)


async def admin_ticket_reply_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return ConversationHandler.END
    tkt_id = (update.callback_query.data or "").split(":")[1] if ":" in (update.callback_query.data or "") else ""
    context.user_data["reply_ticket_id"] = tkt_id
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        f"💬 *Reply to `{tkt_id}`*\n━━━━━━━━━━━━━━━━━━\nSend your reply message (will be delivered to the user):",
        reply_markup=get_cancel_keyboard(f"adm_tkt_v:{tkt_id}"),
    )
    return WAITING_TICKET_REPLY


async def receive_ticket_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    tkt_id = context.user_data.pop("reply_ticket_id", None)
    text = (update.message.text or "").strip() if update.message else ""
    if not tkt_id or not text:
        await update.message.reply_text("❌ Reply cannot be empty.", reply_markup=get_back_home_keyboard("adm_tkts:open:0", "🎫 Tickets"))
        return ConversationHandler.END
    tkt = await get_ticket(tkt_id)
    if not tkt:
        await update.message.reply_text("❌ Ticket not found.", reply_markup=get_back_home_keyboard("adm_tkts:open:0", "🎫 Tickets"))
        return ConversationHandler.END

    await add_ticket_reply(tkt_id, "admin", update.effective_user.id, text)
    await update_ticket_status(tkt_id, "in_progress")
    await log_activity_event("admin", f"Replied to ticket {tkt_id}", user_id=tkt["user_id"], actor_id=update.effective_user.id, scope="admin")

    try:
        await context.bot.send_message(
            tkt["user_id"],
            f"💬 *Support Reply ({tkt_id})*\n━━━━━━━━━━━━━━━━━━\n{escape_markdown(text[:1000])}",
            parse_mode="Markdown",
        )
    except Exception:
        pass

    await update.message.reply_text(
        f"✅ Reply sent for `{tkt_id}`.",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard(f"adm_tkt_v:{tkt_id}", "🎫 View Ticket"),
    )
    return ConversationHandler.END


# ── MAINTENANCE MODE ────────────────────────────────────────────────────────

async def admin_maintenance_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    settings = await get_global_settings()
    enabled = bool(settings.get("maintenance_mode", False))
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🟢 Disable Maintenance" if enabled else "🔴 Enable Maintenance", callback_data="adm_maint_tog")],
        [InlineKeyboardButton("🔙 Admin", callback_data="admin"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])
    await render_screen(
        update,
        f"🧰 *Maintenance Mode*\n━━━━━━━━━━━━━━━━━━\n• *Status:* {'🔴 ENABLED (users paused)' if enabled else '🟢 OFF (normal operation)'}\n\nOwner always bypasses maintenance mode.",
        reply_markup=kb,
    )


async def admin_maintenance_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    settings = await get_global_settings()
    new_val = not bool(settings.get("maintenance_mode", False))
    await update_global_settings(maintenance_mode=new_val)
    await log_activity_event("admin", f"Maintenance mode set to {new_val}", actor_id=update.effective_user.id, scope="admin")
    await safe_answer(update.callback_query, f"Maintenance: {'ON' if new_val else 'OFF'}", show_alert=True)
    await admin_maintenance_callback(update, context)


# ── ADMINISTRATIVE AUDIT LOGS ───────────────────────────────────────────────

async def admin_audit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    parts = (update.callback_query.data or "adm_audit:0").split(":")
    page = max(0, int(parts[1])) if len(parts) > 1 and parts[1].isdigit() else 0

    total, events = await query_activity_events(scope="admin", skip=page * 8, limit=8)
    total_pages = max(1, (total + 7) // 8)
    lines = [f"🛡 *Admin Audit Logs* (`{total}`)", "━━━━━━━━━━━━━━━━━━"]
    if not events:
        lines.append("\n⚪ No administrative audit events recorded yet.")
    else:
        for ev in events:
            when = format_relative_time(ev.get("created_at"))
            summ = escape_markdown(str(ev.get("summary") or "")[:100])
            lines.append(f"• {when} — {summ}")

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"adm_audit:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"adm_audit:{page+1}"))
    kb = InlineKeyboardMarkup([
        nav,
        [InlineKeyboardButton("🔄 Refresh", callback_data=f"adm_audit:{page}"), InlineKeyboardButton("🔙 Admin", callback_data="admin")],
    ])
    await render_screen(update, "\n".join(lines), reply_markup=kb)
