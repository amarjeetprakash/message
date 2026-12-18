"""
Activity & Status handler for Main Bot.
Multi-account aware with immediate inline result polling for health/send checks.
"""

import asyncio
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from db.models import (
    get_all_user_sessions,
    get_multi_account_stats,
    get_user_groups,
    get_plan,
    get_global_settings,
    get_recent_user_failed_logs,
)
from core.database import get_database
from models.bot_action import (
    enqueue_bot_action,
    get_user_action,
    get_recent_user_actions,
)
from models.v2_features import get_user_analytics, query_activity_events
from main_bot.utils.keyboards import (
    get_activity_menu_keyboard,
    get_logs_keyboard,
    get_confirm_keyboard,
    get_action_status_keyboard,
    get_back_home_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    get_active_phone,
    build_account_switcher_row,
    wait_and_render_action,
    format_relative_time,
    format_action_status_icon,
    mask_phone_number,
    escape_markdown,
)

LOGS_PER_PAGE = 6


async def activity_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)

    sessions, groups, plan, global_settings, recent_actions = await asyncio.gather(
        get_all_user_sessions(user_id),
        get_user_groups(user_id),
        get_plan(user_id),
        get_global_settings(),
        get_recent_user_actions(user_id, limit=3),
    )
    active_phone = get_active_phone(context, sessions)
    is_premium = get_plan_state(user_id, plan)["is_premium"]

    active_groups = len([g for g in groups if g.get("enabled", True)])
    failing_groups = len([g for g in groups if g.get("first_fail_at")])
    night_force = (global_settings.get("night_mode_force") or "auto").upper()

    sess_lines = []
    for s in sessions[:4]:
        ph = escape_markdown(s.get("phone", "Unknown"))
        st = escape_markdown(str(s.get("worker_status") or "Idle"))
        score = s.get("health_score", "—")
        sess_lines.append(f"• `{ph}` · ❤️ `{score}%` · _{st}_")
    sess_block = "\n".join(sess_lines) if sess_lines else "⚪ No connected accounts"

    act_lines = []
    for a in recent_actions:
        ic = format_action_status_icon(a.get("status", ""))
        at = escape_markdown(a.get("action_type", ""))
        age = format_relative_time(a.get("created_at"))
        act_lines.append(f"• {ic} `{at}` ({age})")
    act_block = "\n".join(act_lines) if act_lines else "⚪ No recent background tasks"

    acc_line = f"• *Target Account:* `{escape_markdown(active_phone)}`\n" if active_phone else ""
    text = (
        "📈 *Activity & Status*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{acc_line}"
        f"• *Groups:* `{active_groups}/{len(groups)}` active · `{failing_groups}` failing\n"
        f"• *Night Mode:* `{night_force}`\n\n"
        f"📱 *Sessions:*\n{sess_block}\n\n"
        f"🗂 *Recent Tasks:*\n{act_block}"
    )
    kb = get_activity_menu_keyboard(is_premium=is_premium)
    extra_rows = [
        [
            InlineKeyboardButton("📈 Analytics (1d/7d/30d)", callback_data="act_an:1"),
            InlineKeyboardButton("📜 Event Logs", callback_data="act_ev:all:0"),
        ]
    ]
    rows = [*extra_rows, *kb.inline_keyboard]
    switcher = build_account_switcher_row(sessions, active_phone, "activity")
    if switcher:
        rows.insert(0, switcher)
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def activity_stats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade for detailed analytics.", show_alert=True)
        return
    await safe_answer(query)

    sessions = await get_all_user_sessions(user_id)
    phones = [s.get("phone") for s in sessions if s.get("phone")]
    all_stats = await get_multi_account_stats(user_id, phones) if phones else {}

    lines = ["📊 *Detailed Statistics*", "━━━━━━━━━━━━━━━━━━"]
    if not sessions:
        lines.append("⚪ No connected accounts.")
    else:
        for s in sessions:
            phone = s.get("phone", "Unknown")
            st = all_stats.get(phone, {})
            lines.append(
                f"\n📱 `{escape_markdown(phone)}`\n"
                f"  • 24h: `{st.get('today_success', 0)}/{st.get('today_sent', 0)}` ({st.get('today_rate', 0)}%)\n"
                f"  • Lifetime: `{st.get('total_sent', 0)}` sent ({st.get('success_rate', 0)}%)\n"
                f"  • Last Active: {format_relative_time(st.get('last_active'))}"
            )
    await render_screen(update, "\n".join(lines), reply_markup=get_back_home_keyboard("activity_menu", "🔙 Activity"))


async def activity_logs_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    try:
        page = max(0, int((query.data or "act_logs:0").split(":")[1]))
    except (ValueError, IndexError):
        page = 0

    total, logs = await get_recent_user_failed_logs(user_id, limit=LOGS_PER_PAGE, skip=page * LOGS_PER_PAGE)
    total_pages = max(1, (total + LOGS_PER_PAGE - 1) // LOGS_PER_PAGE)
    page = min(page, total_pages - 1)

    lines = [f"📋 *Recent Failures* (`{total}`)", "━━━━━━━━━━━━━━━━━━"]
    if not logs:
        lines.append("\n✅ No recent failed sends recorded!")
    else:
        for lg in logs:
            when = format_relative_time(lg.get("sent_at"))
            st = escape_markdown(str(lg.get("status") or "failed").upper())
            err = escape_markdown(str(lg.get("error") or "Unknown error")[:90])
            cid = lg.get("chat_id", "?")
            lines.append(f"• *[{st}]* `{cid}` · {when}\n  _{err}_")

    await render_screen(update, "\n".join(lines), reply_markup=get_logs_keyboard(page, total_pages))


async def activity_health_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to run live health checks.", show_alert=True)
        return
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "health_check", phone=phone)
    await safe_answer(query, "🩺 Running live health check…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Live Health Check", back_cb="activity_menu", phone=phone
    )


async def activity_check_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to run send tests.", show_alert=True)
        return
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    await safe_answer(query)
    await render_screen(
        update,
        f"🧪 *Run Send Permission Test?*\n━━━━━━━━━━━━━━━━━━\nChecks posting permissions across your active groups on `{escape_markdown(phone or 'active account')}`.\n\nProceed?",
        reply_markup=get_confirm_keyboard("act_check_x", "activity_menu", "✅ Run Test", "❌ Cancel"),
    )


async def activity_check_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium required.", show_alert=True)
        return
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return
    act = await enqueue_bot_action(user_id, "check_send", phone=phone)
    await safe_answer(query, "🧪 Running send test…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Send Permission Test", back_cb="activity_menu", phone=phone
    )


async def activity_ping_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query, "🏓 Pong!")

    db = get_database()
    now = datetime.utcnow()
    workers = await db.worker_status.find({}).sort("last_seen", -1).limit(5).to_list(length=5)
    recent_actions = await get_recent_user_actions(user_id, limit=6)

    w_lines = []
    for w in workers:
        wid = escape_markdown(str(w.get("worker_id", "worker"))[:24])
        ls = w.get("last_seen")
        age_s = int((now - ls).total_seconds()) if ls else 9999
        icon = "🟢" if age_s < 120 else "🔴"
        w_lines.append(f"• {icon} `{wid}` ({format_relative_time(ls)})")
    w_block = "\n".join(w_lines) if w_lines else "ℹ️ No ARQ worker heartbeats (may be running monolithic worker)."

    a_lines = []
    for a in recent_actions:
        ic = format_action_status_icon(a.get("status", ""))
        at = escape_markdown(a.get("action_type", ""))
        aid = a.get("action_id", "")
        a_lines.append(f"• {ic} `{at}` (`{aid}`) · {format_relative_time(a.get('created_at'))}")
    a_block = "\n".join(a_lines) if a_lines else "⚪ No queued tasks yet."

    text = (
        "🏓 *Worker Ping & Tasks*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Bot:* 🟢 Online (`{now.strftime('%H:%M:%S UTC')}`)\n\n"
        f"⚙️ *Workers:*\n{w_block}\n\n"
        f"🗂 *Your Recent Tasks:*\n{a_block}"
    )
    await render_screen(update, text, reply_markup=get_back_home_keyboard("activity_menu", "🔙 Activity"))


async def action_status_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    action_id = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    act = await get_user_action(user_id, action_id)
    if not act:
        await safe_answer(query, "❌ Task not found or expired.", show_alert=True)
        await activity_menu_callback(update, context)
        return

    status = act.get("status", "pending")
    icon = format_action_status_icon(status)
    await safe_answer(query, f"{icon} Status: {status.title()}")

    result = escape_markdown(str(act.get("result") or "Waiting for your connected session to pick up this task…"))
    text = (
        f"{icon} *Task `{escape_markdown(act.get('action_type', ''))}`*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *ID:* `{action_id}`\n"
        f"• *Status:* *{status.upper()}*\n"
        f"• *Updated:* {format_relative_time(act.get('updated_at'))}\n\n"
        f"*Result:*\n{result}"
    )
    back_cb = "ads_menu" if act.get("action_type") in ("show_ads", "set_ad", "remove_ad", "clear_ads", "clear_all") else (
        "groups_menu" if act.get("action_type") in ("addgroup", "import_groups", "list_folders", "addfolder", "clean_groups") else "activity_menu"
    )
    await render_screen(update, text, reply_markup=get_action_status_keyboard(action_id, back_cb=back_cb))


async def analytics_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Real analytics dashboard strictly aggregated from db.send_logs (Today / 7d / 30d)."""
    query = update.callback_query
    user_id = update.effective_user.id
    parts = (query.data or "act_an:1").split(":")
    try:
        days = int(parts[1])
    except (ValueError, IndexError):
        days = 1
    if days not in (1, 7, 30):
        days = 1

    await safe_answer(query)
    data = await get_user_analytics(user_id, days=days)
    label = "Today (24h)" if days == 1 else f"Last {days} Days"

    phone_lines = []
    for bp in data.get("by_phone") or []:
        ph = mask_phone_number(bp.get("_id") or "Unknown")
        phone_lines.append(f"• `{escape_markdown(ph)}` — `{bp.get('delivered', 0)}/{bp.get('total', 0)}` ok")
    phone_block = "\n".join(phone_lines) if phone_lines else "⚪ No delivery records in this period."

    text = (
        f"📈 *Analytics — {label}*\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"• *Total Events:* `{data['total']}`\n"
        f"• *Delivered:* `🟢 {data['delivered']}` · *Failed:* `🔴 {data['failed']}`\n"
        f"• *Rate Limits:* `⏳ {data['flood']}` · *Permission:* `🚫 {data['permission']}`\n"
        f"• *Success Rate:* `{data['success_rate']}%`\n\n"
        f"*By Account:*\n{phone_block}\n\n"
        "_All figures computed directly from recorded send logs._"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'• ' if days == 1 else ''}Today", callback_data="act_an:1"),
            InlineKeyboardButton(f"{'• ' if days == 7 else ''}7 Days", callback_data="act_an:7"),
            InlineKeyboardButton(f"{'• ' if days == 30 else ''}30 Days", callback_data="act_an:30"),
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data=f"act_an:{days}"),
            InlineKeyboardButton("🔙 Activity", callback_data="activity_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])
    await render_screen(update, text, reply_markup=kb)


async def activity_events_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Personal filterable activity event log (strictly scoped to user_id)."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    parts = (query.data or "act_ev:all:0").split(":")
    ev_type = parts[1] if len(parts) > 1 and parts[1] in ("all", "account", "plan", "error", "service") else "all"
    page = max(0, int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else 0

    total, events = await query_activity_events(scope="user", user_id=user_id, event_type=ev_type, skip=page * 6, limit=6)
    total_pages = max(1, (total + 5) // 6)
    page = min(page, total_pages - 1)

    lines = [f"📜 *Activity Logs — {ev_type.title()}* (`{total}`)", "━━━━━━━━━━━━━━━━━━"]
    if not events:
        lines.append("\n⚪ No matching activity events yet.")
    else:
        for ev in events:
            when = format_relative_time(ev.get("created_at"))
            et = escape_markdown(str(ev.get("event_type") or "info").upper())
            summ = escape_markdown(str(ev.get("summary") or "")[:100])
            lines.append(f"• *[{et}]* {when}\n  _{summ}_")

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"act_ev:{ev_type}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"act_ev:{ev_type}:{page+1}"))

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'• ' if ev_type == 'all' else ''}All", callback_data="act_ev:all:0"),
            InlineKeyboardButton(f"{'• ' if ev_type == 'account' else ''}Acct", callback_data="act_ev:account:0"),
            InlineKeyboardButton(f"{'• ' if ev_type == 'plan' else ''}Plan", callback_data="act_ev:plan:0"),
            InlineKeyboardButton(f"{'• ' if ev_type == 'error' else ''}Err", callback_data="act_ev:error:0"),
        ],
        nav,
        [InlineKeyboardButton("🔙 Activity", callback_data="activity_menu"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])
    await render_screen(update, "\n".join(lines), reply_markup=kb)
