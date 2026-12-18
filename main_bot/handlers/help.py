"""
Redesigned tabbed Help & Support handler for Main Bot.
Accurate defaults matching config.py and registered commands.
"""

from telegram import Update
from telegram.ext import ContextTypes

from config import (
    GROUP_GAP_SECONDS,
    MESSAGE_GAP_SECONDS,
    MIN_INTERVAL_MINUTES,
    MAX_GROUPS_PER_USER,
    SUPPORT_HANDLE,
    CHANNEL_USERNAME,
)
from main_bot.utils.keyboards import get_help_keyboard
from main_bot.utils.ui import safe_answer, render_screen


def _build_help_text(tab: str) -> str:
    if tab == "cmds":
        return (
            "⌨️ *Help — Commands Reference*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "*Everything works via buttons!* Optional shortcuts:\n\n"
            "*Bot Commands:*\n"
            "• `/start` — Home control panel\n"
            "• `/dashboard` — Live overview\n"
            "• `/redeem <code>` — Redeem promo code\n"
            "• `/help` — This help menu\n\n"
            "*Saved Messages Shortcuts:*\n"
            "• `.addgroup <url>` / `.rmgroup <id>` / `.groups`\n"
            "• `.import <urls>` / `.export` / `.folders` / `.addfolder`\n"
            "• `.pause` / `.resume` / `.clean` / `.rmpaused` / `.clear`\n"
            "• `.setads` / `.show` / `.remove <id>` / `.clearads`\n"
            "• `.interval <min>` / `.gap` / `.shuffle` / `.copymode`\n"
            "• `.sendmode <seq|cycle|rot|rand|smart>`\n"
            "• `.responder <msg>` / `.status` / `.stats` / `.logs`"
        )
    if tab == "safety":
        return (
            "🛡️ *Help — Safety & Limits*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• *Max Groups:* `{MAX_GROUPS_PER_USER}` per user\n"
            f"• *Default Group Gap:* `{GROUP_GAP_SECONDS}s`\n"
            f"• *Default Message Gap:* `{MESSAGE_GAP_SECONDS}s`\n"
            f"• *Minimum Interval:* `{MIN_INTERVAL_MINUTES} min` (Free: fixed `20m`)\n"
            "• *Night Mode:* Auto-pauses `00:00–06:00 IST`\n"
            "• *Auto-Clean:* Invalid/banned groups are flagged and purged\n"
            "• *Flood Protection:* Adaptive backoff on Telegram limits\n\n"
            f"*Support:* {SUPPORT_HANDLE} · *Channel:* @{CHANNEL_USERNAME.lstrip('@')}"
        )
    return (
        "❓ *Help — Quick Start*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "1. Open *Accounts* → *Open Login Bot* and link Telegram\n"
        "2. Open *Groups* → *Add Group* (or *Bulk Import* / *Folders*)\n"
        "3. Open *Ads* → *Set / Add Ad* (text, photo, video, GIF, or document)\n"
        "4. Configure *Settings* (Interval, Delay Gaps, Send Mode, Responder)\n"
        "5. Monitor delivery in *Dashboard* and *Activity*\n\n"
        "_Everything works directly via buttons — no Saved Messages or dot commands needed. Switch active accounts anytime when multiple accounts are linked._"
    )


async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show tabbed help screen."""
    query = update.callback_query
    await safe_answer(query)
    data = query.data or "help:start"
    tab = data.split(":")[1] if ":" in data else "start"
    if tab not in ("start", "cmds", "safety"):
        tab = "start"
    await render_screen(update, _build_help_text(tab), reply_markup=get_help_keyboard(active_tab=tab))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /help command."""
    await update.message.reply_text(
        _build_help_text("start"),
        parse_mode="Markdown",
        reply_markup=get_help_keyboard(active_tab="start"),
    )
