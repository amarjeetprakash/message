"""
Redesigned Admin Panel handler for Main Bot.
Organized into Users, Subscriptions, Promo Codes, System Health, Services,
Statistics, App Settings, Quick Grant, and Broadcast — all strictly OWNER_ID authorized.
"""

import time
import asyncio
import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from config import OWNER_ID, PLAN_DURATIONS
from db.models import (
    get_admin_stats,
    generate_redeem_code,
    list_redeem_codes,
    delete_redeem_code,
    query_users,
    get_all_users_for_broadcast,
    get_global_settings,
    update_global_settings,
    activate_plan,
    get_plan,
    get_all_connected_sessions,
)
from core.database import get_database
from models.bot_action import get_pending_actions_count
from main_bot.utils.keyboards import (
    get_admin_keyboard,
    get_admin_users_menu_keyboard,
    get_admin_users_list_keyboard,
    get_admin_codes_menu_keyboard,
    get_admin_codes_list_keyboard,
    get_admin_settings_keyboard,
    get_admin_health_keyboard,
    get_admin_upgrade_keyboard,
    get_admin_pfp_keyboard,
    get_broadcast_keyboard,
    get_night_mode_settings_keyboard,
    get_cancel_keyboard,
    get_back_home_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    format_relative_time,
    escape_markdown,
)

# Conversation states
WAITING_BROADCAST_MESSAGE = 1
WAITING_UPGRADE_USER_ID = 2
WAITING_USER_SEARCH = 3

HEALTH_PER_PAGE = 10
USERS_PER_PAGE = 8
CODES_PER_PAGE = 8


def is_owner(user_id: int) -> bool:
    """Server-side authorization check."""
    return user_id == OWNER_ID


async def _deny(update: Update):
    if update.callback_query:
        await safe_answer(update.callback_query, "⛔ Access denied", show_alert=True)
    elif update.message:
        await update.message.reply_text("⛔ Access denied")


# ── ADMIN HUB ───────────────────────────────────────────────────────────────

async def _render_admin_hub(update: Update):
    stats = await get_admin_stats()
    text = (
        "🛠 *Admin Control Panel*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Users:* `{stats['total_users']}` · *Active Plans:* `{stats['paid_active']}`\n"
        f"• *Sessions:* `{stats['connected_sessions']}` · *24h Rate:* `{stats['avg_success_rate']}%`\n\n"
        "Select a category:"
    )
    await render_screen(update, text, reply_markup=get_admin_keyboard())


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    context.user_data.pop("waiting_for", None)
    await _render_admin_hub(update)


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await _render_admin_hub(update)


# ── STATISTICS ──────────────────────────────────────────────────────────────

async def get_stats_text() -> str:
    stats = await get_admin_stats()
    success = stats["success_24h"]
    failed = stats["failed_24h"]
    attempts = success + failed
    rate = stats.get("avg_success_rate", 0)

    return (
        "📊 *Global Statistics*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "*Users & Sessions*\n"
        f"• Total Users: `{stats['total_users']}`\n"
        f"• Connected Sessions: `{stats['connected_sessions']}`\n"
        f"• Active Plans: `{stats['paid_active']}` · Recent Exp: `{stats['expired']}`\n\n"
        "*Delivery (Last 24h)*\n"
        f"• Total Events: `{stats['sends_24h']}`\n"
        f"• Delivered: `{success}` · Failed: `{failed}`\n"
        f"• Success Rate: `{rate}%` (`{success}/{attempts}`)\n\n"
        "*Groups*\n"
        f"• Total Groups: `{stats.get('total_groups', 0)}`\n"
        f"• Currently Failing: `{stats.get('groups_failing', 0)}`\n"
        f"• Maintenance/Skipped (24h): `{stats.get('groups_removed_24h', 0)}`"
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    text = await get_stats_text()
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Refresh", callback_data="admin_stats")],
        [InlineKeyboardButton("🔙 Admin", callback_data="admin"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ]))


async def admin_stats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    text = await get_stats_text()
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Refresh", callback_data="admin_stats")],
        [InlineKeyboardButton("🔙 Admin", callback_data="admin"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ]))


# ── USERS MANAGEMENT ────────────────────────────────────────────────────────

async def admin_users_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    stats = await get_admin_stats()
    text = (
        "👥 *User Management*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Total Users:* `{stats['total_users']}`\n"
        f"• *Connected Sessions:* `{stats['connected_sessions']}`\n"
        f"• *Active Plans:* `{stats['paid_active']}`\n\n"
        "Filter users or search by ID / name:"
    )
    await render_screen(update, text, reply_markup=get_admin_users_menu_keyboard())


async def admin_users_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    parts = (update.callback_query.data or "adm_ul:all:0").split(":")
    filter_type = parts[1] if len(parts) > 1 else "all"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0

    total, users = await query_users(filter_type=filter_type, skip=page * USERS_PER_PAGE, limit=USERS_PER_PAGE)
    total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)
    page = min(page, total_pages - 1)

    text = (
        f"👥 *Users — {filter_type.title()}* (`{total}`)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        + ("Tap a user to view or edit their subscription:" if users else "⚪ No matching users.")
    )
    await render_screen(update, text, reply_markup=get_admin_users_list_keyboard(users, filter_type, page, total_pages))


async def admin_user_search_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return ConversationHandler.END
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "🔍 *Find User*\n━━━━━━━━━━━━━━━━━━\nSend a Telegram *User ID*, `@username`, or first name:",
        reply_markup=get_cancel_keyboard("adm_users_menu"),
    )
    return WAITING_USER_SEARCH


async def receive_user_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    q = (update.message.text or "").strip() if update.message else ""
    if not q:
        await update.message.reply_text("❌ Send a User ID or username.", reply_markup=get_cancel_keyboard("adm_users_menu"))
        return WAITING_USER_SEARCH

    total, users = await query_users(search_query=q, limit=USERS_PER_PAGE)
    if not users:
        await update.message.reply_text(
            f"⚪ No user matched `{escape_markdown(q)}`.",
            parse_mode="Markdown",
            reply_markup=get_admin_users_menu_keyboard(),
        )
        return ConversationHandler.END

    await update.message.reply_text(
        f"🔍 *Search Results* (`{total}`)\n━━━━━━━━━━━━━━━━━━\nTap a user to manage:",
        parse_mode="Markdown",
        reply_markup=get_admin_users_list_keyboard(users, "all", 0, 1),
    )
    return ConversationHandler.END


# ── SYSTEM HEALTH (Paginated, safe from 4096-char overflow) ─────────────────

async def admin_health_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)

    parts = (update.callback_query.data or "admin_health:all:0").split(":")
    filter_type = parts[1] if len(parts) > 1 and parts[1] in ("all", "issues") else "all"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0

    sessions = await get_all_connected_sessions()
    rows = []
    for s in sessions:
        uid = s.get("user_id")
        if not uid:
            continue
        streak = s.get("error_streak", 0)
        score = s.get("health_score", max(0, 100 - (streak * 10)))
        if filter_type == "issues" and score >= 80 and streak == 0:
            continue
        icon = "🔴" if (score < 50 or streak > 5) else ("🟡" if (score < 80 or streak > 0) else "🟢")
        phone = escape_markdown(s.get("phone", "Unknown"))
        st = escape_markdown(str(s.get("worker_status") or "Idle"))
        rows.append(f"{icon} `{phone}` · `{score}%` · err `{streak}` · _{st}_")

    total = len(rows)
    total_pages = max(1, (total + HEALTH_PER_PAGE - 1) // HEALTH_PER_PAGE)
    page = min(page, total_pages - 1)
    chunk = rows[page * HEALTH_PER_PAGE : (page + 1) * HEALTH_PER_PAGE]

    body = "\n".join(chunk) if chunk else "⚪ No matching sessions."
    text = (
        f"🩺 *System Health — {filter_type.title()}* (`{total}`)\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{body}\n\n"
        "🟢 80–100% · 🟡 50–79% · 🔴 <50%"
    )
    await render_screen(update, text, reply_markup=get_admin_health_keyboard(filter_type, page, total_pages))


# ── SERVICE MONITORING ──────────────────────────────────────────────────────

async def admin_services_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)

    db = get_database()
    t0 = time.monotonic()
    mongo_status = "🔴 Down"
    try:
        await db.command("ping")
        ms = int((time.monotonic() - t0) * 1000)
        mongo_status = f"🟢 Online ({ms}ms)"
    except Exception:
        pass

    redis_status = "⚪ Unavailable"
    try:
        from core.redis_client import redis_health_check
        ok = await redis_health_check()
        redis_status = "🟢 Online" if ok else "🔴 Down"
    except Exception:
        pass

    now = datetime.datetime.utcnow()
    workers = await db.worker_status.find({}).sort("last_seen", -1).limit(5).to_list(length=5)
    pending_actions, settings = await asyncio.gather(
        get_pending_actions_count(),
        get_global_settings(),
    )

    w_lines = []
    for w in workers:
        ls = w.get("last_seen")
        age = int((now - ls).total_seconds()) if ls else 9999
        ic = "🟢" if age < 120 else "🔴"
        w_lines.append(f"  {ic} `{escape_markdown(str(w.get('worker_id', ''))[:22])}` · {format_relative_time(ls)}")
    w_block = "\n".join(w_lines) if w_lines else "  ℹ️ No ARQ worker heartbeats recorded"

    text = (
        "📡 *Service Monitoring*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *MongoDB:* {mongo_status}\n"
        f"• *Redis:* {redis_status}\n"
        f"• *Night Mode:* `{(settings.get('night_mode_force') or 'auto').upper()}`\n"
        f"• *Pending Bot Actions:* `{pending_actions}`\n\n"
        f"*Worker Heartbeats:*\n{w_block}"
    )
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Refresh", callback_data="adm_services")],
        [InlineKeyboardButton("🔙 Admin", callback_data="admin"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ]))


# ── PROMO CODES ─────────────────────────────────────────────────────────────

async def admin_codes_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    unused_total, _ = await list_redeem_codes("unused", limit=1)
    used_total, _ = await list_redeem_codes("used", limit=1)
    text = (
        "🎟 *Promo Codes*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Unused:* `{unused_total}` · *Used:* `{used_total}`\n\n"
        "Tap a tier to generate a single-use code, or browse existing codes:"
    )
    await render_screen(update, text, reply_markup=get_admin_codes_menu_keyboard())


async def admin_codes_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    parts = (update.callback_query.data or "adm_cl:unused:0").split(":")
    filter_type = parts[1] if len(parts) > 1 and parts[1] in ("unused", "used") else "unused"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0

    total, codes = await list_redeem_codes(filter_type, skip=page * CODES_PER_PAGE, limit=CODES_PER_PAGE)
    total_pages = max(1, (total + CODES_PER_PAGE - 1) // CODES_PER_PAGE)
    page = min(page, total_pages - 1)

    lines = [f"🎟 *{filter_type.title()} Codes* (`{total}`)", "━━━━━━━━━━━━━━━━━━"]
    if not codes:
        lines.append("⚪ No codes found.")
    elif filter_type == "used":
        for c in codes:
            lines.append(f"• `{c.get('code')}` ({c.get('plan_type', '').upper()}) → `{c.get('used_by')}`")
    else:
        lines.append("Tap any code button below to delete it:")
    await render_screen(update, "\n".join(lines), reply_markup=get_admin_codes_list_keyboard(codes, filter_type, page, total_pages))


async def admin_code_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    parts = (update.callback_query.data or "").split(":")
    code_val = parts[1] if len(parts) > 1 else ""
    page = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    ok = await delete_redeem_code(code_val)
    await safe_answer(update.callback_query, "🗑 Code deleted." if ok else "Code already used or missing.", show_alert=True)
    # Re-render unused codes list
    total, codes = await list_redeem_codes("unused", skip=page * CODES_PER_PAGE, limit=CODES_PER_PAGE)
    total_pages = max(1, (total + CODES_PER_PAGE - 1) // CODES_PER_PAGE)
    page = min(page, total_pages - 1)
    await render_screen(
        update,
        f"🎟 *Unused Codes* (`{total}`)\n━━━━━━━━━━━━━━━━━━\n" + ("Tap any code to delete it:" if codes else "⚪ No unused codes."),
        reply_markup=get_admin_codes_list_keyboard(codes, "unused", page, total_pages),
    )


async def gen_code_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    plan_type = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    if plan_type not in PLAN_DURATIONS:
        await safe_answer(query, "Invalid tier.", show_alert=True)
        return
    code = await generate_redeem_code(plan_type)
    days = PLAN_DURATIONS[plan_type]
    await safe_answer(query, f"✅ Generated {plan_type.upper()} code!")
    text = (
        "🎟 *Promo Code Generated*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Code:* `{escape_markdown(code)}`\n"
        f"• *Tier:* `{plan_type.upper()}` (`{days}` days)\n"
        f"• *Scope:* Single-use\n\n"
        f"User command: `/redeem {escape_markdown(code)}`"
    )
    await render_screen(update, text, reply_markup=get_admin_codes_menu_keyboard())


async def generate_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    if not context.args or context.args[0].lower() not in PLAN_DURATIONS:
        valid = "|".join(PLAN_DURATIONS.keys())
        await update.message.reply_text(f"⚠️ *Usage:* `/generate <{valid}>`", parse_mode="Markdown")
        return
    plan_type = context.args[0].lower()
    code = await generate_redeem_code(plan_type)
    days = PLAN_DURATIONS[plan_type]
    await update.message.reply_text(
        f"🎟 *Code:* `{escape_markdown(code)}` · `{plan_type.upper()}` ({days}d)",
        parse_mode="Markdown",
    )


# ── APP SETTINGS (Night Mode, Branding, PFP Pool) ───────────────────────────

async def admin_settings_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    settings = await get_global_settings()
    night_mode = settings.get("night_mode_force", "auto")
    from shared.pfp_manager import get_profile_photos
    pfp_count = len(get_profile_photos())
    text = (
        "⚙️ *App Settings*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Night Mode:* `{night_mode.upper()}`\n"
        f"• *PFP Pool:* `{pfp_count}` photo(s)\n\n"
        "Configure global runtime settings:"
    )
    await render_screen(update, text, reply_markup=get_admin_settings_keyboard(night_mode))


async def admin_nightmode_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    settings = await get_global_settings()
    current = (settings.get("night_mode_force") or "auto").lower()
    text = (
        "🌙 *Global Night Mode*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Current:* `{current.upper()}`\n\n"
        "• *FORCE ON:* Pause all accounts now\n"
        "• *FORCE OFF:* Never pause for night mode\n"
        "• *AUTO:* Pause `00:00–06:00 IST`"
    )
    await render_screen(update, text, reply_markup=get_night_mode_settings_keyboard(current))


async def set_nightmode_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    mode = (update.callback_query.data or "").split(":")[1] if ":" in (update.callback_query.data or "") else ""
    if mode not in ("on", "off", "auto"):
        await safe_answer(update.callback_query, "Invalid mode.", show_alert=True)
        return
    await update_global_settings(night_mode_force=mode)
    await safe_answer(update.callback_query, f"✅ Night Mode: {mode.upper()}", show_alert=True)
    await admin_nightmode_callback(update, context)


async def nightmode_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    settings = await get_global_settings()
    current = (settings.get("night_mode_force") or "auto").lower()
    await update.message.reply_text(
        f"🌙 *Global Night Mode:* `{current.upper()}`",
        parse_mode="Markdown",
        reply_markup=get_night_mode_settings_keyboard(current),
    )


async def admin_enforce_all_branding_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    try:
        await update_global_settings(force_branding_check_at=datetime.datetime.utcnow())
        await safe_answer(update.callback_query, "🔄 Global branding check queued (runs within 60s).", show_alert=True)
    except Exception as e:
        await safe_answer(update.callback_query, f"❌ Error: {e}", show_alert=True)


async def admin_pfp_pool_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    from shared.pfp_manager import get_profile_photos
    count = len(get_profile_photos())
    text = (
        "📸 *Profile Photo Pool*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Photos in Pool:* `{count}`\n\n"
        "Send any photo directly to this bot chat to add it to the pool."
    )
    await render_screen(update, text, reply_markup=get_admin_pfp_keyboard())


async def admin_set_all_pfp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    from shared.pfp_manager import set_all_connected_sessions_pfp, get_profile_photos
    if not get_profile_photos():
        await safe_answer(update.callback_query, "⚠️ PFP pool is empty. Upload a photo first.", show_alert=True)
        return
    await safe_answer(update.callback_query, "🖼 Updating free account PFPs…", show_alert=True)
    status_msg = await update.callback_query.message.reply_text("⏳ *Updating profile photos…*", parse_mode="Markdown")
    res = await set_all_connected_sessions_pfp()
    await status_msg.edit_text(
        "✅ *Bulk PFP Update Complete*\n━━━━━━━━━━━━━━━━━━\n"
        f"• Total: `{res['total']}` · OK: `{res['success']}` · Failed: `{res['failed']}`",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("adm_settings_menu", "🔙 App Settings"),
    )


async def admin_upload_photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id) or not update.message or not update.message.photo:
        return
    photo_file = await update.message.photo[-1].get_file()
    file_bytes = await photo_file.download_as_bytearray()
    from shared.pfp_manager import save_profile_photo, get_profile_photos
    save_profile_photo(file_bytes, f"pfp_{photo_file.file_unique_id}.jpg")
    total = len(get_profile_photos())
    await update.message.reply_text(
        f"✅ *Added to PFP Pool* (`{total}` total)",
        parse_mode="Markdown",
        reply_markup=get_admin_pfp_keyboard(),
    )


async def setallpfp_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    from shared.pfp_manager import set_all_connected_sessions_pfp, get_profile_photos
    if not get_profile_photos():
        await update.message.reply_text("⚠️ PFP pool is empty. Upload photos first.")
        return
    status_msg = await update.message.reply_text("⏳ *Updating profile photos…*", parse_mode="Markdown")
    res = await set_all_connected_sessions_pfp()
    await status_msg.edit_text(
        f"✅ Total: `{res['total']}` · OK: `{res['success']}` · Failed: `{res['failed']}`",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("adm_settings_menu", "🔙 App Settings"),
    )


# ── BROADCAST ───────────────────────────────────────────────────────────────

async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await update.message.reply_text(
        "📢 *Global Broadcast*\n━━━━━━━━━━━━━━━━━━\nSelect target audience:",
        parse_mode="Markdown",
        reply_markup=get_broadcast_keyboard(),
    )


async def admin_broadcast_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "📢 *Global Broadcast*\n━━━━━━━━━━━━━━━━━━\nSelect target audience:",
        reply_markup=get_broadcast_keyboard(),
    )


async def broadcast_target_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return ConversationHandler.END
    target = (update.callback_query.data or "").split(":")[1] if ":" in (update.callback_query.data or "") else "all"
    context.user_data["broadcast_target"] = target
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        f"📢 *Broadcast → {target.upper()}*\n━━━━━━━━━━━━━━━━━━\n"
        "Send the message to broadcast (text, photo, video, GIF, voice, audio, sticker, or document):",
        reply_markup=get_cancel_keyboard("admin"),
    )
    return WAITING_BROADCAST_MESSAGE


async def receive_broadcast_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    message = update.message
    if message.text and message.text.strip() == "/cancel":
        await message.reply_text("Broadcast cancelled.", reply_markup=get_back_home_keyboard("admin", "🛠 Admin"))
        return ConversationHandler.END

    target = context.user_data.pop("broadcast_target", "all")
    user_ids = list(dict.fromkeys(await get_all_users_for_broadcast(target)))
    total = len(user_ids)
    if total == 0:
        await message.reply_text("⚪ No users matched that target.", reply_markup=get_back_home_keyboard("admin", "🛠 Admin"))
        return ConversationHandler.END

    status_msg = await message.reply_text(f"📤 Sending to `{total}` user(s)…", parse_mode="Markdown")
    semaphore = asyncio.Semaphore(25)
    success = failed = processed = 0

    async def send_one(uid):
        nonlocal success, failed, processed
        async with semaphore:
            try:
                await context.bot.copy_message(chat_id=uid, from_chat_id=message.chat_id, message_id=message.message_id)
                success += 1
            except Exception:
                failed += 1
            finally:
                processed += 1
                if processed % 50 == 0 or processed == total:
                    try:
                        await status_msg.edit_text(
                            f"📤 *Broadcasting…* `{processed}/{total}`\n✅ `{success}` · ❌ `{failed}`",
                            parse_mode="Markdown",
                        )
                    except Exception:
                        pass

    await asyncio.gather(*(send_one(uid) for uid in user_ids))
    await status_msg.edit_text(
        f"✅ *Broadcast Complete*\n━━━━━━━━━━━━━━━━━━\n• Delivered: `{success}`\n• Failed: `{failed}`",
        parse_mode="Markdown",
        reply_markup=get_back_home_keyboard("admin", "🛠 Admin"),
    )
    return ConversationHandler.END


# ── QUICK GRANT / UPGRADE ───────────────────────────────────────────────────

async def admin_upgrade_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return ConversationHandler.END
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "⚡ *Quick Grant / Upgrade*\n━━━━━━━━━━━━━━━━━━\nSend the numeric *Telegram User ID*:",
        reply_markup=get_cancel_keyboard("admin"),
    )
    return WAITING_UPGRADE_USER_ID


async def receive_upgrade_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        return ConversationHandler.END
    raw = (update.message.text or "").strip() if update.message else ""
    if raw == "/cancel":
        await update.message.reply_text("Cancelled.", reply_markup=get_back_home_keyboard("admin", "🛠 Admin"))
        return ConversationHandler.END
    if not raw.isdigit():
        await update.message.reply_text("❌ Invalid ID — send digits only.", reply_markup=get_cancel_keyboard("admin"))
        return WAITING_UPGRADE_USER_ID

    target_uid = int(raw)
    plan = await get_plan(target_uid)
    curr = (plan.get("plan_type") or "none").upper() if plan else "NONE"
    await update.message.reply_text(
        f"👤 *User:* `{target_uid}`\n• *Current:* `{curr}`\n\nSelect tier to activate:",
        parse_mode="Markdown",
        reply_markup=get_admin_upgrade_keyboard(target_uid),
    )
    return ConversationHandler.END


async def admin_upgrade_perform_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    parts = (query.data or "").split(":")
    if len(parts) < 3 or not parts[1].isdigit() or parts[2] not in PLAN_DURATIONS:
        await safe_answer(query, "Invalid upgrade request.", show_alert=True)
        return

    target_uid = int(parts[1])
    tier = parts[2]
    await activate_plan(target_uid, tier)
    days = PLAN_DURATIONS[tier]
    await safe_answer(query, f"✅ Upgraded {target_uid} ({tier.upper()})", show_alert=True)
    await render_screen(
        update,
        f"✅ *Plan Upgraded*\n━━━━━━━━━━━━━━━━━━\n• User: `{target_uid}`\n• Tier: `{tier.upper()}` (`{days}` days)",
        reply_markup=get_back_home_keyboard("admin", "🛠 Admin"),
    )
    try:
        await context.bot.send_message(
            target_uid,
            f"🎊 *Plan Upgraded!*\n\nYou received *{days} days* of *{tier.upper()}* access.",
            parse_mode="Markdown",
        )
    except Exception:
        pass


async def upgrade_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    if len(context.args) < 2 or not context.args[0].isdigit() or context.args[1].lower() not in PLAN_DURATIONS:
        await update.message.reply_text("⚠️ *Usage:* `/upgrade <user_id> <trial|week|month|3month|6month|1year>`", parse_mode="Markdown")
        return
    uid = int(context.args[0])
    tier = context.args[1].lower()
    await activate_plan(uid, tier)
    days = PLAN_DURATIONS[tier]
    await update.message.reply_text(f"✅ User `{uid}` upgraded to `{tier.upper()}` ({days}d).", parse_mode="Markdown")
    try:
        await context.bot.send_message(uid, f"🎊 *Plan Upgraded!* Granted *{days} days* of *{tier.upper()}*.", parse_mode="Markdown")
    except Exception:
        pass


async def free_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_owner(update.effective_user.id):
        await _deny(update)
        return
    args = context.args or []
    target_user_id = None
    days = 365
    if update.message.reply_to_message and update.message.reply_to_message.from_user:
        target_user_id = update.message.reply_to_message.from_user.id
        if args and args[0].isdigit():
            days = int(args[0])
    elif args and args[0].isdigit():
        target_user_id = int(args[0])
        if len(args) > 1 and args[1].isdigit():
            days = int(args[1])

    if not target_user_id:
        await update.message.reply_text("⚠️ *Usage:* `/free <user_id> [days]`", parse_mode="Markdown")
        return
    from models.plan import extend_plan
    await extend_plan(target_user_id, days)
    await update.message.reply_text(
        f"✅ Granted `{days}` days free premium to `{target_user_id}`.",
        parse_mode="Markdown",
    )
    try:
        await context.bot.send_message(
            target_user_id,
            f"🎉 You were granted *{days} days* of *Premium Access*!",
            parse_mode="Markdown",
        )
    except Exception:
        pass
