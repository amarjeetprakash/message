"""
Support Tickets & Guided Onboarding handler for Spinify Ads Bot V2.
"""

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from config import OWNER_ID, SUPPORT_URL
from models.v2_features import (
    create_ticket,
    list_user_tickets,
    get_ticket,
    log_activity_event,
)
from main_bot.utils.keyboards import get_cancel_keyboard, get_back_home_keyboard
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    format_relative_time,
    allow_action_click,
    escape_markdown,
)

WAITING_TICKET_SUBJECT = 60
WAITING_TICKET_BODY = 61

_ONBOARD_STEPS = {
    1: (
        "👋 *Welcome to Spinify Ads* (1/4)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Manage your Telegram ad workflows from one button-driven panel—no commands required.\n\n"
        "• Connect authorized accounts\n"
        "• Organize groups & ad drafts\n"
        "• Track real analytics & activity logs"
    ),
    2: (
        "🔐 *Account Authorization* (2/4)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Link your account securely via *Login Bot* using OTP (and 2FA if enabled).\n\n"
        "• Phone numbers are masked in dashboards\n"
        "• Never share passwords in ordinary chats\n"
        "• Disconnect anytime from *My Accounts*"
    ),
    3: (
        "👥 *Groups & Permissions* (3/4)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Add only authorized destination groups where your account has permission to post.\n\n"
        "• Respects slow mode & group restrictions\n"
        "• Pause, search, or remove any group anytime\n"
        "• Automatic night-mode & flood backoff"
    ),
    4: (
        "🚀 *Ads, Analytics & Plans* (4/4)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "• Save text or media ads & reusable *Drafts*\n"
        "• Check *Analytics* (Today / 7d / 30d)\n"
        "• Free tier includes core features; upgrade in *My Subscription* for custom intervals & modes\n\n"
        "Ready to start?"
    ),
}

_FAQ_TEXT = (
    "❓ *Frequently Asked Questions*\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "*Q: Are dot commands still used?*\n"
    "No—dot commands have been completely removed. All features are controlled via buttons in Main Bot.\n\n"
    "*Q: Can I manage multiple accounts?*\n"
    "Yes. Use the *Active Account Switcher* at the top of Dashboard, Groups, Ads, and Activity.\n\n"
    "*Q: Why is a group marked failing?*\n"
    "Usually due to missing posting permissions, slow mode, or account restrictions. Check *Groups → Fail*.\n\n"
    "*Q: How do I disconnect safely?*\n"
    "Go to *My Accounts → Select Account → Disconnect Account* and confirm."
)

_TROUBLE_TEXT = (
    "🛠 *Troubleshooting*\n"
    "━━━━━━━━━━━━━━━━━━\n"
    "• *Task stuck on Pending:* Ensure your worker/listener service is running, then tap *Refresh Status*.\n"
    "• *Ads not showing:* Tap *My Ads → Sync Saved Ads*.\n"
    "• *OTP not arriving:* Check phone country code and Telegram service messages, then tap *Resend Code*.\n"
    "• *Still stuck?* Open a *Support Ticket* below."
)


async def onboarding_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await safe_answer(query)
    parts = (query.data or "onboard:1").split(":")
    try:
        step = max(1, min(4, int(parts[1])))
    except (ValueError, IndexError):
        step = 1

    nav = []
    if step > 1:
        nav.append(InlineKeyboardButton("◀ Back", callback_data=f"onboard:{step-1}"))
    if step < 4:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"onboard:{step+1}"))
    else:
        nav.append(InlineKeyboardButton("🚀 Open Dashboard", callback_data="dashboard"))

    kb = InlineKeyboardMarkup([
        nav,
        [InlineKeyboardButton("➕ Connect Account", callback_data="add_account"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])
    await render_screen(update, _ONBOARD_STEPS[step], reply_markup=kb)


async def support_hub_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await safe_answer(query)
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎫 Create Ticket", callback_data="tkt_new"),
            InlineKeyboardButton("📂 My Tickets", callback_data="tkt_list:0"),
        ],
        [
            InlineKeyboardButton("🧭 Onboarding Tour", callback_data="onboard:1"),
            InlineKeyboardButton("❓ FAQ", callback_data="sup_faq"),
        ],
        [
            InlineKeyboardButton("🛠 Troubleshooting", callback_data="sup_trouble"),
            InlineKeyboardButton("💬 Direct Support", url=SUPPORT_URL),
        ],
        [
            InlineKeyboardButton("🔙 Help", callback_data="help:start"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])
    await render_screen(
        update,
        "🆘 *Support Center*\n━━━━━━━━━━━━━━━━━━\nCreate a support ticket, track replies, or browse quick guides:",
        reply_markup=kb,
    )


async def support_faq_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    await render_screen(update, _FAQ_TEXT, reply_markup=get_back_home_keyboard("support_hub", "🔙 Support"))


async def support_trouble_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    await render_screen(update, _TROUBLE_TEXT, reply_markup=get_back_home_keyboard("support_hub", "🔙 Support"))


async def ticket_new_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await safe_answer(query)
    await render_screen(
        update,
        "🎫 *New Support Ticket* (1/2)\n━━━━━━━━━━━━━━━━━━\nEnter a short *subject* (e.g. `Cannot link account`):",
        reply_markup=get_cancel_keyboard("support_hub"),
    )
    return WAITING_TICKET_SUBJECT


async def receive_ticket_subject(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = (update.message.text or "").strip() if update.message else ""
    if len(raw) < 3 or len(raw) > 120:
        await update.message.reply_text("❌ Subject must be 3–120 characters.", reply_markup=get_cancel_keyboard("support_hub"))
        return WAITING_TICKET_SUBJECT
    context.user_data["tkt_subject"] = raw
    await update.message.reply_text(
        "🎫 *New Support Ticket* (2/2)\n━━━━━━━━━━━━━━━━━━\nNow describe your issue clearly (up to 2000 chars):",
        parse_mode="Markdown",
        reply_markup=get_cancel_keyboard("support_hub"),
    )
    return WAITING_TICKET_BODY


async def receive_ticket_body(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not allow_action_click(user.id, "tkt_submit", cooldown_s=3.0):
        return ConversationHandler.END
    raw = (update.message.text or "").strip() if update.message else ""
    if len(raw) < 5 or len(raw) > 2000:
        await update.message.reply_text("❌ Description must be 5–2000 characters.", reply_markup=get_cancel_keyboard("support_hub"))
        return WAITING_TICKET_BODY

    subject = context.user_data.pop("tkt_subject", "Support Request")
    tkt = await create_ticket(user.id, subject, raw, username=user.username)
    await log_activity_event("service", f"Created support ticket {tkt['ticket_id']}", user_id=user.id, scope="user")

    await update.message.reply_text(
        f"✅ *Ticket Created*\n━━━━━━━━━━━━━━━━━━\n• *ID:* `{tkt['ticket_id']}`\n• *Subject:* {escape_markdown(subject)}\n• *Status:* 🟢 Open\n\nYou will be notified here when support replies.",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("tkt_list:0", "📂 My Tickets"),
    )
    if OWNER_ID:
        try:
            await context.bot.send_message(
                OWNER_ID,
                f"🎫 *New Ticket `{tkt['ticket_id']}`*\nFrom: `{user.id}`\nSubject: {escape_markdown(subject)}",
                parse_mode="Markdown",
            )
        except Exception:
            pass
    return ConversationHandler.END


async def ticket_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    try:
        page = max(0, int((query.data or "tkt_list:0").split(":")[1]))
    except (ValueError, IndexError):
        page = 0

    total, tickets = await list_user_tickets(user_id, skip=page * 6, limit=6)
    total_pages = max(1, (total + 5) // 6)
    rows = []
    for t in tickets:
        ic = {"open": "🟢", "in_progress": "🟡", "resolved": "✅", "closed": "⚪"}.get(t.get("status"), "•")
        rows.append([InlineKeyboardButton(f"{ic} {t['ticket_id']} — {t['subject'][:24]}", callback_data=f"tkt_v:{t['ticket_id']}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"tkt_list:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"tkt_list:{page+1}"))
    rows.append(nav)
    rows.append([InlineKeyboardButton("🎫 New Ticket", callback_data="tkt_new"), InlineKeyboardButton("🔙 Support", callback_data="support_hub")])

    text = f"📂 *My Tickets* (`{total}`)\n━━━━━━━━━━━━━━━━━━\n" + ("Tap a ticket to view status and replies:" if tickets else "⚪ You have no support tickets yet.")
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def ticket_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    tkt_id = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    tkt = await get_ticket(tkt_id, user_id=user_id)
    if not tkt:
        await safe_answer(query, "Ticket not found.", show_alert=True)
        return
    await safe_answer(query)
    replies = tkt.get("replies") or []
    rep_lines = [
        f"• *{('Support' if r.get('role') == 'admin' else 'You')}:* {escape_markdown(r.get('text', '')[:300])}"
        for r in replies[-5:]
    ]
    rep_block = ("\n\n*Replies:*\n" + "\n".join(rep_lines)) if rep_lines else "\n\n_No replies yet._"
    text = (
        f"🎫 *{tkt['ticket_id']}* — `{tkt['status'].upper()}`\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• *Subject:* {escape_markdown(tkt['subject'])}\n"
        f"• *Updated:* {format_relative_time(tkt.get('updated_at'))}\n\n"
        f"{escape_markdown(tkt['message'][:600])}"
        f"{rep_block}"
    )
    await render_screen(update, text, reply_markup=get_back_home_keyboard("tkt_list:0", "📂 My Tickets"))
