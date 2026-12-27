"""SaaS Admin Panel router — strictly enforced server-side OWNER_ID guard."""

from __future__ import annotations

import asyncio
import csv
import io

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import AdminStates
from spinify.bot_main.ui import render_card
from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.security import escape_html, is_owner, make_user_stage_dir, sanitize_filename
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import groups as groups_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import payments as payments_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.db.repositories import tickets as tickets_repo
from spinify.db.repositories import users as users_repo
from spinify.services import payments as payment_svc
from spinify.services.formatting import format_dt
from spinify.services.notifications import notify_user

router = Router(name="admin")


def _guard(user_id: int) -> bool:
    return is_owner(user_id)


@router.callback_query(F.data == "adm:menu")
async def cb_menu(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        await call.answer("Unauthorized", show_alert=True)
        return
    await state.clear()
    await call.answer()

    await render_card(call, await _build_admin_stats_text(), reply_markup=kb.admin_menu_kb())


@router.callback_query(F.data.startswith("adm:users:"))
async def cb_users(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        await call.answer("Unauthorized", show_alert=True)
        return
    await call.answer()
    _, _, ftype, page_s = call.data.split(":")
    page = int(page_s)
    total, rows = await users_repo.query_users(filter_type=ftype, skip=page * 8, limit=8)
    lines = [
        f"• <code>{u['user_id']}</code> @{escape_html(u.get('username') or '—')} · Accts: <code>{u.get('connected_count', 0)}</code>"
        for u in rows
    ]
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="All", callback_data="adm:users:all:0"),
        InlineKeyboardButton(text="Connected", callback_data="adm:users:connected:0"),
        InlineKeyboardButton(text="Premium", callback_data="adm:users:premium:0"),
    )
    b.row(
        InlineKeyboardButton(text="🔍 Search User", callback_data="adm:user_search"),
        InlineKeyboardButton(text="🎁 Grant Days", callback_data="adm:grant_prompt"),
    )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"adm:users:{ftype}:{page - 1}"))
    if (page + 1) * 8 < total:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"adm:users:{ftype}:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"))
    await render_card(call, f"<b>👥 Users — {ftype} ({total})</b>\n\n" + ("\n".join(lines) or "<i>None</i>"), reply_markup=b.as_markup())


@router.callback_query(F.data == "adm:user_search")
async def cb_user_search(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await state.set_state(AdminStates.user_search)
    await render_card(call, "<b>🔍 Search Users</b>\n\nSend a Telegram user ID, @username, or name:")


@router.message(AdminStates.user_search, F.text)
async def msg_user_search(message: Message, state: FSMContext) -> None:
    if not _guard(message.from_user.id):
        return
    q = (message.text or "").strip()
    await state.clear()
    total, rows = await users_repo.query_users(search_query=q, limit=10)
    lines = [
        f"• <code>{u['user_id']}</code> @{escape_html(u.get('username') or '—')} · Accts: <code>{u.get('connected_count', 0)}</code>"
        for u in rows
    ]
    await message.answer(
        f"<b>Search Results ({total})</b>\n\n" + ("\n".join(lines) or "<i>No users matched.</i>"),
        reply_markup=kb.admin_menu_kb(),
    )


@router.callback_query(F.data == "adm:grant_prompt")
async def cb_grant_prompt(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await state.set_state(AdminStates.grant_days)
    await render_card(call, "Send <code>user_id days</code> to grant premium days.\nExample: <code>123456789 30</code>")


@router.message(AdminStates.grant_days, F.text)
async def msg_grant_days(message: Message, state: FSMContext) -> None:
    if not _guard(message.from_user.id):
        return
    parts = (message.text or "").split()
    await state.clear()
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].lstrip("-").isdigit():
        await message.answer("Format: <code>user_id days</code>", reply_markup=kb.admin_menu_kb())
        return
    uid, days = int(parts[0]), int(parts[1])
    if days >= 0:
        await plans_repo.extend_plan(uid, days, plan_type="admin_grant")
    else:
        await plans_repo.reduce_plan(uid, abs(days))
    await logs_repo.log_event("admin", f"Adjusted user {uid} by {days}d", scope="admin", actor_id=message.from_user.id, user_id=uid)
    await message.answer(f"✅ Updated user <code>{uid}</code> by <code>{days:+d}</code> days.", reply_markup=kb.admin_menu_kb())


@router.callback_query(F.data.startswith("adm:payments:"))
async def _render_payments(call: CallbackQuery, status: str = "pending", page: int = 0) -> None:
    total, rows = await payments_repo.list_payments(status=status, skip=page * 6, limit=6)
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="Pending", callback_data="adm:payments:pending:0"),
        InlineKeyboardButton(text="Verified", callback_data="adm:payments:verified:0"),
        InlineKeyboardButton(text="All", callback_data="adm:payments:all:0"),
    )
    lines = []
    for r in rows:
        lines.append(f"• <code>{r['record_id']}</code> | u:<code>{r['user_id']}</code> | ₹{r['amount_inr']:.0f} | UTR: <code>{escape_html(r.get('reference') or '—')}</code>")
        if r.get("status") == "pending":
            b.row(
                InlineKeyboardButton(text=f"✅ {r['record_id']}", callback_data=f"adm:pay_ok:{r['record_id']}"),
                InlineKeyboardButton(text=f"❌ {r['record_id']}", callback_data=f"adm:pay_no:{r['record_id']}"),
            )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"adm:payments:{status}:{page - 1}"))
    if (page + 1) * 6 < total:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"adm:payments:{status}:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(
        InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(call, f"<b>💰 Payments — {status} ({total})</b>\n\n" + ("\n".join(lines) or "<i>Empty</i>"), reply_markup=b.as_markup())


async def cb_payments(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    _, _, status, page_s = call.data.split(":")
    await _render_payments(call, status=status, page=int(page_s))


@router.callback_query(F.data.startswith("adm:pay_ok:"))
async def cb_pay_ok(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    rid = call.data.split(":")[-1]
    ok, msg, rec = await payment_svc.approve_order(rid, call.from_user.id)
    if ok and rec:
        await notify_user(int(rec["user_id"]), f"🎉 <b>Payment Verified!</b>\nOrder <code>{rid}</code> approved (+{rec['days']} days added).")
    await call.answer(msg, show_alert=True)
    await _render_payments(call, status="pending", page=0)


@router.callback_query(F.data.startswith("adm:pay_no:"))
async def cb_pay_no(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    rid = call.data.split(":")[-1]
    ok, msg, rec = await payment_svc.reject_order(rid, call.from_user.id)
    if ok and rec:
        await notify_user(int(rec["user_id"]), f"❌ Payment <code>{rid}</code> could not be verified. Contact support if needed.")
    await call.answer(msg, show_alert=True)
    await _render_payments(call, status="pending", page=0)


@router.callback_query(F.data.startswith("adm:subs:"))
async def cb_subs(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    _, _, ftype, page_s = call.data.split(":")
    page = int(page_s)
    total, rows = await plans_repo.query_subscriptions(ftype, skip=page * 8, limit=8)
    lines = [f"• <code>{r['user_id']}</code> [{r.get('plan_type')}] exp <code>{format_dt(r.get('expires_at'))}</code>" for r in rows]
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="Active", callback_data="adm:subs:active:0"),
        InlineKeyboardButton(text="Expiring", callback_data="adm:subs:expiring:0"),
        InlineKeyboardButton(text="Expired", callback_data="adm:subs:expired:0"),
    )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"adm:subs:{ftype}:{page - 1}"))
    if (page + 1) * 8 < total:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"adm:subs:{ftype}:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(
        InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(call, f"<b>💎 Subscriptions — {ftype} ({total})</b>\n\n" + ("\n".join(lines) or "<i>None</i>"), reply_markup=b.as_markup())


async def _render_codes(call: CallbackQuery) -> None:
    total, rows = await plans_repo.list_redeem_codes("unused", limit=8)
    b = InlineKeyboardBuilder()
    s = get_settings()
    for pkey in ("trial", "week", "month", "3month"):
        b.row(InlineKeyboardButton(text=f"➕ Generate {s.plan_labels.get(pkey, pkey)}", callback_data=f"adm:gen_code:{pkey}"))
    b.row(InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"))
    lines = [f"• <code>{c['code']}</code> ({c['duration_days']}d · {c['plan_type']})" for c in rows]
    await render_card(call, f"<b>🎟 Unused Promo Codes ({total})</b>\n\n" + ("\n".join(lines) or "<i>None</i>"), reply_markup=b.as_markup())


@router.callback_query(F.data == "adm:codes")
async def cb_codes(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await _render_codes(call)


@router.callback_query(F.data.startswith("adm:gen_code:"))
async def cb_gen_code(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    pkey = call.data.split(":")[-1]
    doc = await plans_repo.generate_redeem_code(pkey)
    await call.answer(f"Created {doc['code']}", show_alert=True)
    await _render_codes(call)


@router.callback_query(F.data.startswith("adm:tickets:"))
async def cb_tickets(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    _, _, status, page_s = call.data.split(":")
    page = int(page_s)
    total, rows = await tickets_repo.list_admin_tickets(status=status, skip=page * 6, limit=6)
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="Open", callback_data="adm:tickets:open:0"),
        InlineKeyboardButton(text="All", callback_data="adm:tickets:all:0"),
    )
    for t in rows:
        b.row(InlineKeyboardButton(text=f"[{t['status']}] {t['ticket_id']} | {t['subject'][:20]}", callback_data=f"adm:tkt_rep:{t['ticket_id']}"))
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Prev", callback_data=f"adm:tickets:{status}:{page - 1}"))
    if (page + 1) * 6 < total:
        nav.append(InlineKeyboardButton(text="Next ▶️", callback_data=f"adm:tickets:{status}:{page + 1}"))
    if nav:
        b.row(*nav)
    b.row(
        InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(call, f"<b>🎫 Support Tickets — {status} ({total})</b>", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("adm:tkt_rep:"))
async def cb_tkt_rep(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    tid = call.data.split(":")[-1]
    await state.update_data(adm_tid=tid)
    await state.set_state(AdminStates.ticket_reply)
    await render_card(call, f"Send admin reply for ticket <code>{tid}</code> (marks it resolved):")


@router.message(AdminStates.ticket_reply, F.text)
async def msg_tkt_rep(message: Message, state: FSMContext) -> None:
    if not _guard(message.from_user.id):
        return
    tid = (await state.get_data()).get("adm_tid")
    await state.clear()
    if tid:
        await tickets_repo.add_reply(tid, "admin", message.from_user.id, message.text or "")
        await tickets_repo.update_status(tid, "resolved")
        t = await tickets_repo.get_ticket(tid)
        if t:
            await notify_user(int(t["user_id"]), f"📩 <b>Support Reply ({tid})</b>\n\n{escape_html(message.text or '')}")
    await message.answer("✅ Reply sent and ticket marked resolved.", reply_markup=kb.admin_menu_kb())


@router.callback_query(F.data == "adm:broadcast")
async def cb_broadcast(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await state.set_state(AdminStates.broadcast)
    await render_card(call, "<b>📢 Broadcast Message</b>\n\nSend the HTML message to broadcast to all users:")


@router.message(AdminStates.broadcast, F.text)
async def msg_broadcast(message: Message, state: FSMContext) -> None:
    if not _guard(message.from_user.id):
        return
    await state.clear()
    ids = await users_repo.get_broadcast_user_ids("all")
    sent, failed = 0, 0
    for uid in ids:
        try:
            await message.bot.send_message(uid, message.text or "")
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await logs_repo.log_event("admin", f"Broadcast sent={sent} failed={failed}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"📢 Broadcast complete: <code>{sent}</code> sent, <code>{failed}</code> failed.", reply_markup=kb.admin_menu_kb())


@router.callback_query(F.data == "adm:limits")
async def cb_limits(call: CallbackQuery, state: FSMContext | None = None) -> None:
    if not _guard(call.from_user.id):
        await call.answer("Unauthorized", show_alert=True)
        return
    if state is not None:
        await state.clear()
    await call.answer()
    await _render_limits_card(call)


async def _render_limits_card(call: CallbackQuery) -> None:
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="Prem +25", callback_data="adm:lim_bump:prem:25"),
        InlineKeyboardButton(text="Prem +50", callback_data="adm:lim_bump:prem:50"),
        InlineKeyboardButton(text="Prem +100", callback_data="adm:lim_bump:prem:100"),
    )
    b.row(
        InlineKeyboardButton(text="Free +5", callback_data="adm:lim_bump:free:5"),
        InlineKeyboardButton(text="Free +10", callback_data="adm:lim_bump:free:10"),
        InlineKeyboardButton(text="Free +25", callback_data="adm:lim_bump:free:25"),
    )
    b.row(InlineKeyboardButton(text="✏️ Set Custom Limits", callback_data="adm:lim_custom"))
    b.row(
        InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    text = (
        f"<b>📈 Global Group Limits (All Users)</b>\n\n"
        f"<blockquote>"
        f"<b>Premium Users</b>  <code>{prem_cap}</code> groups / account\n"
        f"<b>Free Users</b>     <code>{free_cap}</code> groups / account"
        f"</blockquote>\n\n"
        f"Changes apply immediately to <b>all users</b>."
    )
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("adm:lim_bump:"))
async def cb_lim_bump(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    _, _, tier, delta_s = call.data.split(":")
    delta = int(delta_s)
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    if tier == "prem":
        new_prem = min(5000, prem_cap + delta)
        await config_repo.update_global_settings(max_groups_premium=new_prem)
        await logs_repo.log_event("admin", f"Upgraded global premium limit to {new_prem}", scope="admin", actor_id=call.from_user.id)
        await call.answer(f"Premium limit → {new_prem} for all users!")
    else:
        new_free = min(1000, free_cap + delta)
        await config_repo.update_global_settings(max_groups_free=new_free)
        await logs_repo.log_event("admin", f"Upgraded global free limit to {new_free}", scope="admin", actor_id=call.from_user.id)
        await call.answer(f"Free limit → {new_free} for all users!")
    await _render_limits_card(call)


@router.callback_query(F.data == "adm:lim_custom")
async def cb_lim_custom(call: CallbackQuery, state: FSMContext) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await state.set_state(AdminStates.set_group_limit)
    await render_card(
        call,
        "<b>✏️ Set Custom Group Limits</b>\n\n"
        "Send <code>&lt;premium_limit&gt; [free_limit]</code>:\n"
        "• Example (both): <code>250 25</code>\n"
        "• Example (premium only): <code>300</code>",
    )


@router.message(AdminStates.set_group_limit, F.text)
async def msg_lim_custom(message: Message, state: FSMContext) -> None:
    if not _guard(message.from_user.id):
        return
    parts = (message.text or "").split()
    await state.clear()
    if not parts or not parts[0].isdigit() or (len(parts) >= 2 and not parts[1].isdigit()):
        await message.answer("Usage: send <code>250 25</code> or <code>300</code>", reply_markup=kb.admin_menu_kb())
        return
    new_prem = max(1, min(5000, int(parts[0])))
    updates = {"max_groups_premium": new_prem}
    summary = f"Premium limit → {new_prem}"
    if len(parts) >= 2:
        new_free = max(1, min(1000, int(parts[1])))
        updates["max_groups_free"] = new_free
        summary += f", Free limit → {new_free}"
    await config_repo.update_global_settings(**updates)
    await logs_repo.log_event("admin", f"Global group limits: {summary}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"✅ Updated for <b>all users</b>: {summary}", reply_markup=kb.admin_menu_kb())


@router.message(Command("setgrouplimit"))
async def cmd_setgrouplimit(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    parts = (command.args or "").split()
    if not parts or not parts[0].isdigit() or (len(parts) >= 2 and not parts[1].isdigit()):
        prem_cap, free_cap = await config_repo.get_effective_group_limits()
        await message.answer(
            f"Current caps: Premium <code>{prem_cap}</code> · Free <code>{free_cap}</code>\n"
            f"Usage: <code>/setgrouplimit &lt;premium_limit&gt; [free_limit]</code>"
        )
        return
    new_prem = max(1, min(5000, int(parts[0])))
    updates = {"max_groups_premium": new_prem}
    summary = f"Premium <code>{new_prem}</code>"
    if len(parts) >= 2:
        new_free = max(1, min(1000, int(parts[1])))
        updates["max_groups_free"] = new_free
        summary += f" · Free <code>{new_free}</code>"
    await config_repo.update_global_settings(**updates)
    await logs_repo.log_event("admin", f"/setgrouplimit {parts}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"✅ Group limits updated for <b>all users</b>: {summary}")


async def _render_global(call: CallbackQuery) -> None:
    g = await config_repo.get_global_settings()
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text=f"Maintenance: {'ON' if g.get('maintenance_mode') else 'OFF'}", callback_data="adm:g_maint"),
        InlineKeyboardButton(text=f"Night: {g.get('night_mode_force', 'auto')}", callback_data="adm:g_night"),
    )
    b.row(InlineKeyboardButton(text=f"📈 Group Limits ({prem_cap} / {free_cap})", callback_data="adm:limits"))
    b.row(
        InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(
        call,
        f"<b>⚙️ Global Settings</b>\n\n"
        f"<blockquote>"
        f"<b>Maintenance</b>   {'ON' if g.get('maintenance_mode') else 'OFF'}\n"
        f"<b>Night Mode</b>    <code>{g.get('night_mode_force', 'auto')}</code> (2.5× slow pacing)\n"
        f"<b>Group Caps</b>    Prem <code>{prem_cap}</code> · Free <code>{free_cap}</code>"
        f"</blockquote>",
        reply_markup=b.as_markup(),
    )


@router.callback_query(F.data == "adm:global")
async def cb_global(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    await _render_global(call)


@router.callback_query(F.data == "adm:g_maint")
async def cb_g_maint(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    g = await config_repo.get_global_settings()
    new_val = not bool(g.get("maintenance_mode"))
    await config_repo.update_global_settings(maintenance_mode=new_val)
    await call.answer(f"Maintenance: {'ON' if new_val else 'OFF'}")
    await _render_global(call)


@router.callback_query(F.data == "adm:g_night")
async def cb_g_night(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    g = await config_repo.get_global_settings()
    order = ["auto", "on", "off"]
    nxt = order[(order.index(g.get("night_mode_force", "auto")) + 1) % 3]
    await config_repo.update_global_settings(night_mode_force=nxt)
    await call.answer(f"Night mode: {nxt}")
    await _render_global(call)


@router.callback_query(F.data == "adm:system")
async def cb_system(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    redis_ok, redis_msg = await get_cache().ping()
    pending_actions = await actions_repo.count_pending()
    workers = await payments_repo.list_worker_heartbeats()
    w_lines = [f"• <code>{w['worker_id']}</code> — {w['active_accounts']} acct(s)" for w in workers]
    text = (
        f"<b>🩺 System Health</b>\n\n"
        f"<blockquote>"
        f"<b>Cache</b>           {escape_html(redis_msg)}\n"
        f"<b>Pending Actions</b> <code>{pending_actions}</code>\n"
        f"<b>Live Workers</b>    <code>{len(workers)}</code>"
        f"</blockquote>\n"
        + ("\n".join(w_lines) if w_lines else "<i>No recent worker heartbeats.</i>")
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔄 Refresh", callback_data="adm:system"))
    b.row(InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"))
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "adm:audit")
async def cb_audit(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    total, rows = await logs_repo.query_events(scope="admin", limit=10)
    lines = [f"• <code>{format_dt(r.get('created_at'))}</code> {escape_html(r.get('summary', ''))}" for r in rows]
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Admin", callback_data="adm:menu"))
    await render_card(call, f"<b>📜 Admin Audit Logs ({total})</b>\n\n" + ("\n".join(lines) or "<i>Empty</i>"), reply_markup=b.as_markup())


@router.callback_query(F.data == "adm:export_csv")
async def cb_export_csv(call: CallbackQuery) -> None:
    if not _guard(call.from_user.id):
        return
    await call.answer()
    _, rows = await payments_repo.list_payments(status="all", limit=500)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["record_id", "user_id", "plan_type", "amount_inr", "days", "status", "method", "reference", "created_at"])
    for r in rows:
        w.writerow([r.get("record_id"), r.get("user_id"), r.get("plan_type"), r.get("amount_inr"), r.get("days"), r.get("status"), r.get("method"), r.get("reference"), r.get("created_at")])
    await call.message.answer_document(BufferedInputFile(buf.getvalue().encode("utf-8"), filename="spinify_payments.csv"))


# ══════════════════════════════════════════════════════════════════════════════
#  OWNER-ONLY SLASH COMMANDS (regular users remain 100% button-driven)
# ══════════════════════════════════════════════════════════════════════════════

async def _build_admin_stats_text() -> str:
    total_u, conn_s, sub_stats, send_24, rev, grp_counts, caps = await asyncio.gather(
        users_repo.count_users(),
        sessions_repo.count_connected_sessions(),
        plans_repo.get_subscription_stats(),
        logs_repo.get_global_send_stats(24),
        payments_repo.get_revenue_summary(),
        groups_repo.count_total_and_failing_groups(),
        config_repo.get_effective_group_limits(),
    )
    return (
        f"<b>🛡 SaaS Admin Console</b>\n\n"
        f"<blockquote>"
        f"<b>Users</b>         <code>{total_u}</code>  |  <b>Sessions</b>  <code>{conn_s}</code>\n"
        f"<b>Active Plans</b>  <code>{sub_stats['active']}</code> (Paid: <code>{sub_stats['paid_active']}</code>)\n"
        f"<b>Groups</b>        <code>{grp_counts[0]}</code> (Fail: <code>{grp_counts[1]}</code>)\n"
        f"<b>Group Caps</b>    Prem <code>{caps[0]}</code> · Free <code>{caps[1]}</code>\n"
        f"<b>24h Sends</b>     <code>{send_24['success']}/{send_24['total']}</code> (<code>{send_24['success_rate']}%</code>)\n"
        f"<b>Revenue 30d</b>   <b>₹{rev['total_30d']:.0f}</b>  |  Pending: <code>{rev['pending_count']}</code>"
        f"</blockquote>"
    )


def _is_owner_msg(message: Message) -> bool:
    return bool(message.from_user and _guard(message.from_user.id))


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not _is_owner_msg(message):
        return
    await state.clear()
    await message.answer(await _build_admin_stats_text(), reply_markup=kb.admin_menu_kb())


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not _is_owner_msg(message):
        return
    await message.answer(await _build_admin_stats_text(), reply_markup=kb.admin_menu_kb())


@router.message(Command("upgrade"))
async def cmd_upgrade(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    parts = (command.args or "").split()
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].lstrip("-").isdigit():
        await message.answer("Usage: <code>/upgrade &lt;user_id&gt; &lt;days&gt;</code>")
        return
    uid, days = int(parts[0]), int(parts[1])
    if days >= 0:
        await plans_repo.extend_plan(uid, days, plan_type="admin_grant")
    else:
        await plans_repo.reduce_plan(uid, abs(days))
    await logs_repo.log_event(
        "admin", f"/upgrade {uid} {days:+d}d", scope="admin", actor_id=message.from_user.id, user_id=uid
    )
    await message.answer(f"✅ Updated user <code>{uid}</code> by <code>{days:+d}</code> days.")


@router.message(Command("generate"))
async def cmd_generate(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    s = get_settings()
    parts = (command.args or "").split()
    if not parts or parts[0] not in s.plan_durations:
        tiers = ", ".join(s.plan_durations.keys())
        await message.answer(f"Usage: <code>/generate &lt;tier&gt; [count]</code>\nTiers: <code>{tiers}</code>")
        return
    tier = parts[0]
    count = 1
    if len(parts) >= 2 and parts[1].isdigit():
        count = max(1, min(20, int(parts[1])))
    codes = []
    for _ in range(count):
        doc = await plans_repo.generate_redeem_code(tier)
        codes.append(f"<code>{doc['code']}</code> ({doc['duration_days']}d)")
    await logs_repo.log_event(
        "admin", f"/generate {count}x {tier}", scope="admin", actor_id=message.from_user.id
    )
    await message.answer(f"<b>🎟 Generated {count} code(s) [{tier}]</b>\n" + "\n".join(codes))


@router.message(Command("nightmode"))
async def cmd_nightmode(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    val = (command.args or "").strip().lower()
    if val not in ("auto", "on", "off"):
        g = await config_repo.get_global_settings()
        await message.answer(
            f"Current night mode: <code>{g.get('night_mode_force', 'auto')}</code>\n"
            f"Usage: <code>/nightmode auto|on|off</code>"
        )
        return
    await config_repo.update_global_settings(night_mode_force=val)
    await logs_repo.log_event("admin", f"/nightmode {val}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"✅ Global night mode set to <code>{val}</code>.")


@router.message(Command("maintenance"))
async def cmd_maintenance(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        g = await config_repo.get_global_settings()
        state_lbl = "on" if g.get("maintenance_mode") else "off"
        await message.answer(
            f"Current maintenance mode: <code>{state_lbl}</code>\n"
            f"Usage: <code>/maintenance on|off</code>"
        )
        return
    enabled = val == "on"
    await config_repo.update_global_settings(maintenance_mode=enabled)
    await logs_repo.log_event("admin", f"/maintenance {val}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"✅ Maintenance mode set to <code>{val}</code>.")


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    body = (command.args or "").strip()
    if not body:
        await message.answer("Usage: <code>/broadcast &lt;HTML message&gt;</code>")
        return
    ids = await users_repo.get_broadcast_user_ids("all")
    sent, failed = 0, 0
    for uid in ids:
        try:
            await message.bot.send_message(uid, body)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await logs_repo.log_event(
        "admin", f"/broadcast sent={sent} failed={failed}", scope="admin", actor_id=message.from_user.id
    )
    await message.answer(f"📢 Broadcast complete: <code>{sent}</code> sent, <code>{failed}</code> failed.")


@router.message(Command("approve"))
async def cmd_approve(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    rid = (command.args or "").strip().upper()
    if not rid:
        await message.answer("Usage: <code>/approve &lt;PAY-XXXXXXXX&gt;</code>")
        return
    ok, msg, rec = await payment_svc.approve_order(rid, message.from_user.id)
    if ok and rec:
        await notify_user(
            int(rec["user_id"]),
            f"🎉 <b>Payment Verified!</b>\nOrder <code>{rid}</code> approved (+{rec['days']} days added).",
        )
    await message.answer(("✅ " if ok else "❌ ") + escape_html(msg))


@router.message(Command("reject"))
async def cmd_reject(message: Message, command: CommandObject) -> None:
    if not _is_owner_msg(message):
        return
    rid = (command.args or "").strip().upper()
    if not rid:
        await message.answer("Usage: <code>/reject &lt;PAY-XXXXXXXX&gt;</code>")
        return
    ok, msg, rec = await payment_svc.reject_order(rid, message.from_user.id)
    if ok and rec:
        await notify_user(
            int(rec["user_id"]),
            f"❌ Payment <code>{rid}</code> could not be verified. Contact support if needed.",
        )
    await message.answer(("✅ " if ok else "❌ ") + escape_html(msg))


@router.message(Command("health"))
async def cmd_health(message: Message) -> None:
    if not _is_owner_msg(message):
        return
    _, redis_msg = await get_cache().ping()
    pending_actions = await actions_repo.count_pending()
    workers = await payments_repo.list_worker_heartbeats()
    w_lines = [f"• <code>{w['worker_id']}</code> — {w['active_accounts']} acct(s)" for w in workers]
    await message.answer(
        f"<b>🩺 System Health</b>\n\n"
        f"<blockquote>"
        f"<b>Cache</b>           {escape_html(redis_msg)}\n"
        f"<b>Pending Actions</b> <code>{pending_actions}</code>\n"
        f"<b>Live Workers</b>    <code>{len(workers)}</code>"
        f"</blockquote>\n"
        + ("\n".join(w_lines) if w_lines else "<i>No recent worker heartbeats.</i>")
    )


@router.message(Command("setallpfp"))
async def cmd_setallpfp(message: Message) -> None:
    if not _is_owner_msg(message):
        return
    replied = message.reply_to_message
    if not replied or not replied.photo:
        await message.answer("Reply to a photo with <code>/setallpfp</code> to queue it on all connected accounts.")
        return
    sessions = await sessions_repo.get_all_connected_sessions()
    if not sessions:
        await message.answer("No connected sessions found.")
        return
    queued = 0
    for sess in sessions:
        uid = int(sess["user_id"])
        phone = str(sess["phone"])
        stage_dir = make_user_stage_dir(get_settings().pfp_dir, uid)
        target = stage_dir / sanitize_filename(f"owner_pfp_{message.message_id}_{phone[-4:]}.jpg")
        await message.bot.download(replied.photo[-1], destination=target)
        await actions_repo.enqueue(uid, "setpfp", phone=phone, payload={"media_path": str(target)})
        queued += 1
    await logs_repo.log_event("admin", f"/setallpfp queued={queued}", scope="admin", actor_id=message.from_user.id)
    await message.answer(f"✅ Queued PFP update across <code>{queued}</code> connected account(s).")
