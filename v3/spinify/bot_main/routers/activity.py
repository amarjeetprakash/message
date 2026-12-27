"""Activity & Analytics router — real MongoDB aggregations, logs, health check, test send."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.ui import render_card
from spinify.core.security import escape_html
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.services.formatting import format_dt, progress_bar

router = Router(name="activity")


async def _active_phone(user_id: int) -> str | None:
    cfg = await config_repo.get_user_config(user_id)
    if cfg.get("selected_phone"):
        return cfg["selected_phone"]
    sessions = await sessions_repo.get_user_sessions(user_id, connected_only=True)
    return sessions[0]["phone"] if sessions else None


async def _render_analytics(call: CallbackQuery, hours: int) -> None:
    stats = await logs_repo.get_user_analytics(call.from_user.id, hours=hours)
    label = {24: "Last 24 Hours", 168: "Last 7 Days", 720: "Last 30 Days"}.get(hours, f"{hours}h")
    text = (
        f"<b>📈 Analytics — {label}</b>\n\n"
        f"<b>Delivery Rate</b>  {progress_bar(stats['success_rate'] / 100)} <code>{stats['success_rate']}%</code>\n\n"
        f"<blockquote>"
        f"<b>Total Attempts</b>  <code>{stats['total']}</code>\n"
        f"<b>Delivered</b>       <code>{stats['success']}</code>\n"
        f"<b>Failed</b>          <code>{stats['failed']}</code>\n"
        f"<b>Flood/Peer</b>      <code>{stats['flood']}</code>\n"
        f"<b>Removed/Skip</b>    <code>{stats['removed']}</code>"
        f"</blockquote>"
    )
    await render_card(call, text, reply_markup=kb.activity_menu_kb(hours))


@router.callback_query(F.data == "act:menu")
async def cb_menu(call: CallbackQuery) -> None:
    await call.answer()
    await _render_analytics(call, 24)


@router.callback_query(F.data.startswith("act:range:"))
async def cb_range(call: CallbackQuery) -> None:
    await call.answer()
    hours = int(call.data.split(":")[-1])
    await _render_analytics(call, hours)


@router.callback_query(F.data == "act:events")
async def cb_events(call: CallbackQuery) -> None:
    await call.answer()
    total, rows = await logs_repo.query_events(scope="user", user_id=call.from_user.id, limit=10)
    lines = [f"• <code>{format_dt(r.get('created_at'))}</code> [{r.get('event_type')}] {escape_html(r.get('summary', ''))}" for r in rows]
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Analytics", callback_data="act:menu"))
    text = f"<b>📋 Activity Events ({total})</b>\n\n" + ("\n".join(lines) if lines else "<i>No events recorded yet.</i>")
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "act:fails")
async def cb_fails(call: CallbackQuery) -> None:
    await call.answer()
    total, rows = await logs_repo.get_failed_logs(call.from_user.id, limit=8)
    blocks = []
    for r in rows:
        st = str(r.get("status") or "failed").upper()
        icon = "🚨" if st == "PEER_FLOOD" else ("⏳" if st == "FLOOD_WAIT" else "⚠️")
        err = (r.get("error") or st)[:95]
        blocks.append(
            f"{icon} <b>{escape_html(st)}</b> · <code>{format_dt(r.get('sent_at'))}</code>\n"
            f"   Group <code>{r.get('chat_id')}</code> — {escape_html(err)}"
        )
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="🔄 Refresh", callback_data="act:fails"),
        InlineKeyboardButton(text="🩺 Health Check", callback_data="act:health"),
    )
    b.row(
        InlineKeyboardButton(text="⬅️ Analytics", callback_data="act:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    body = "\n\n".join(blocks) if blocks else "<i>Clean! No recent delivery failures.</i>"
    text = f"<b>⚠️ Failed Delivery Logs ({total})</b>\n\n{body}"
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "act:queue")
async def cb_queue(call: CallbackQuery) -> None:
    await call.answer()
    rows = await actions_repo.get_recent(call.from_user.id, limit=8)
    lines = [f"• <code>{r['action_type']}</code> [{r['status']}] — {escape_html((r.get('result') or 'waiting...')[:55])}" for r in rows]
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔄 Refresh", callback_data="act:queue"))
    b.row(InlineKeyboardButton(text="⬅️ Analytics", callback_data="act:menu"))
    text = "<b>📡 Recent Worker Actions</b>\n\n" + ("\n".join(lines) if lines else "<i>No queued actions.</i>")
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "act:health")
async def cb_health(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    await actions_repo.enqueue(call.from_user.id, "health_check", phone=phone)
    await call.answer("Health check queued! View results in Action Queue.", show_alert=True)


@router.callback_query(F.data == "act:test_send")
async def cb_test_send(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    await actions_repo.enqueue(call.from_user.id, "check_send", phone=phone)
    await call.answer("Test send queued! Check Action Queue shortly.", show_alert=True)
