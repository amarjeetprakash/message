"""
Redesigned Account Management handler for Login Bot.
Verifies ownership, shows real stats, and uses safe index-based callbacks.
"""

from telegram import Update
from telegram.ext import ContextTypes

from db.models import get_all_user_sessions, disconnect_session, get_account_stats
from login_bot.utils.keyboards import (
    get_manage_accounts_keyboard,
    get_account_options_keyboard,
    get_disconnect_confirm_keyboard,
    get_login_welcome_keyboard,
)
from shared.utils import escape_markdown, safe_reply


async def _resolve_account(user_id: int, data: str):
    accounts = await get_all_user_sessions(user_id)
    if ":" not in data:
        return None, -1, accounts
    token = data.split(":", 1)[1]
    if data.startswith(("manage_acc_i:", "disc_acc_i:", "conf_disc_i:")) and token.isdigit():
        idx = int(token)
        if 0 <= idx < len(accounts):
            return accounts[idx], idx, accounts
        return None, -1, accounts
    # Legacy phone-based lookup (strictly scoped to user's own accounts)
    idx = next((i for i, a in enumerate(accounts) if a.get("phone") == token), -1)
    if idx >= 0:
        return accounts[idx], idx, accounts
    return None, -1, accounts


async def manage_accounts_callback(update: Update, context: ContextTypes.DEFAULT_TYPE, answer_query: bool = True):
    """List all connected accounts for the user."""
    query = update.callback_query
    if answer_query:
        try:
            await query.answer()
        except Exception:
            pass

    accounts = await get_all_user_sessions(update.effective_user.id)
    if not accounts:
        await safe_reply(
            update,
            "📱 *Connected Accounts*\n━━━━━━━━━━━━━━━━━━\n⚪ No accounts connected yet.\n\nTap *Connect New* to link your first account.",
            reply_markup=get_manage_accounts_keyboard([]),
        )
        return

    await safe_reply(
        update,
        f"📱 *Connected Accounts ({len(accounts)})*\n━━━━━━━━━━━━━━━━━━\nSelect an account to view status or disconnect:",
        reply_markup=get_manage_accounts_keyboard(accounts),
    )


async def manage_acc_details_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show verified details for a specific owned account."""
    query = update.callback_query
    user_id = update.effective_user.id
    acc, idx, _ = await _resolve_account(user_id, query.data or "")
    if not acc:
        try:
            await query.answer("❌ Account not found.", show_alert=True)
        except Exception:
            pass
        await manage_accounts_callback(update, context, answer_query=False)
        return

    try:
        await query.answer()
    except Exception:
        pass

    phone = acc.get("phone", "Unknown")
    stats = await get_account_stats(user_id, phone)
    status = "🟢 Connected" if acc.get("connected") else "🔴 Disconnected"
    health = acc.get("health_score", "—")
    worker_status = escape_markdown(str(acc.get("worker_status") or "Idle"))

    text = (
        f"📱 *Account* — `{escape_markdown(phone)}`\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Status:* {status}\n"
        f"• *Worker:* _{worker_status}_\n"
        f"• *Health:* `{health}%`\n"
        f"• *Sent:* `{stats.get('total_sent', 0)}` ({stats.get('success_rate', 0)}%)"
    )
    await safe_reply(update, text, reply_markup=get_account_options_keyboard(idx))


async def disconnect_acc_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ask confirmation before disconnecting an owned account."""
    query = update.callback_query
    acc, idx, _ = await _resolve_account(update.effective_user.id, query.data or "")
    if not acc:
        try:
            await query.answer("❌ Account not found.", show_alert=True)
        except Exception:
            pass
        await manage_accounts_callback(update, context, answer_query=False)
        return

    try:
        await query.answer()
    except Exception:
        pass

    text = (
        "⚠️ *Confirm Disconnection*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Disconnect `{escape_markdown(acc.get('phone', ''))}`?\n\n"
        "This stops all forwarding tasks for this account."
    )
    await safe_reply(update, text, reply_markup=get_disconnect_confirm_keyboard(idx))


async def confirm_disconnect_acc_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Execute verified disconnection for an owned account."""
    query = update.callback_query
    user_id = update.effective_user.id
    acc, _, _ = await _resolve_account(user_id, query.data or "")
    if not acc:
        try:
            await query.answer("Account already disconnected.", show_alert=True)
        except Exception:
            pass
        await manage_accounts_callback(update, context, answer_query=False)
        return

    await disconnect_session(user_id, acc["phone"])
    try:
        await query.answer("✅ Account disconnected", show_alert=True)
    except Exception:
        pass
    await manage_accounts_callback(update, context, answer_query=False)


async def login_home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Return to dynamic Login Bot welcome screen."""
    from login_bot.handlers.start import build_login_welcome
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        pass
    text = await build_login_welcome(update.effective_user)
    await safe_reply(update, text, reply_markup=get_login_welcome_keyboard())
