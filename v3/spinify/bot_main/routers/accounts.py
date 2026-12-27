"""Accounts router — multi-account switcher, health, pause/resume, proxy, PFP, restart."""

from __future__ import annotations

from typing import Optional
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import AccountStates, GroupStates
from spinify.bot_main.ui import render_card
from spinify.core.config import get_settings
from spinify.core.security import escape_html, make_user_stage_dir, mask_phone, sanitize_filename
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.services.formatting import format_dt
from spinify.services.proxy import mask_proxy_url, parse_proxy_url

router = Router(name="accounts")


async def _render_accounts_list(call: CallbackQuery) -> None:
    uid = call.from_user.id
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    cfg = await config_repo.get_user_config(uid)
    sel = cfg.get("selected_phone") or (sessions[0]["phone"] if sessions else None)
    mask = bool(cfg.get("mask_phone", True))

    if not sessions:
        text = (
            "<b>📱 My Accounts</b>\n\n"
            "No Telegram accounts connected yet.\n"
            "Tap the button below to connect via our secure Login Bot."
        )
    else:
        lines = []
        for s in sessions:
            score = sessions_repo.compute_health_score(s)
            mark = "★" if s["phone"] == sel else "•"
            st = "Paused" if s.get("paused") else "Active"
            lines.append(f"{mark} <code>{escape_html(mask_phone(s['phone'], mask))}</code> — {st} · HP <code>{score}%</code>")
        text = "<b>📱 My Accounts</b>\n\n" + "\n".join(lines) + "\n\nSelect an account to manage:"
    await render_card(call, text, reply_markup=kb.accounts_kb(sessions, sel, mask))


@router.callback_query(F.data == "acct:list")
async def cb_list(call: CallbackQuery, state: Optional[FSMContext] = None) -> None:
    if state is not None:
        await state.clear()
    await call.answer()
    await _render_accounts_list(call)


async def _render_account_view(call: CallbackQuery, idx: int) -> None:
    uid = call.from_user.id
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if not (0 <= idx < len(sessions)):
        await render_card(call, "Account not found.", reply_markup=kb.accounts_kb(sessions, None))
        return
    s = sessions[idx]
    cfg = await config_repo.get_user_config(uid)
    mask = bool(cfg.get("mask_phone", True))
    hp = sessions_repo.compute_health_score(s)
    text = (
        f"<b>📱 Account Details</b>\n\n"
        f"<blockquote>"
        f"<b>Phone</b>      <code>{escape_html(mask_phone(s['phone'], mask))}</code>\n"
        f"<b>Status</b>     {'⏸ Paused' if s.get('paused') else '🟢 Active'}\n"
        f"<b>Health</b>     <code>{hp}%</code>\n"
        f"<b>Delivered</b>  <code>{s.get('stats_success', 0)} / {s.get('stats_total', 0)}</code>\n"
        f"<b>Proxy</b>      <code>{escape_html(mask_proxy_url(s.get('proxy_url')))}</code>\n"
        f"<b>Last Seen</b>  {escape_html(format_dt(s.get('last_active_at'), cfg.get('timezone', 'Asia/Kolkata')))}"
        f"</blockquote>"
    )
    await render_card(call, text, reply_markup=kb.account_detail_kb(idx, bool(s.get("paused")), connected=bool(s.get("connected"))))


@router.callback_query(F.data.startswith("acct:view:"))
async def cb_view(call: CallbackQuery) -> None:
    await call.answer()
    idx = int(call.data.split(":")[-1])
    await _render_account_view(call, idx)


@router.callback_query(F.data.startswith("acct:add_grp:"))
async def cb_add_group_here(call: CallbackQuery, state: FSMContext) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if not (0 <= idx < len(sessions)) or not sessions[idx].get("connected"):
        await call.answer("This account is not connected. Reconnect via Login Bot first.", show_alert=True)
        return
    phone = sessions[idx]["phone"]
    cfg = await config_repo.get_user_config(uid)
    await state.update_data(target_group_phone=phone)
    await state.set_state(GroupStates.add_single)
    await call.answer()
    await render_card(
        call,
        f"<b>➕ Add Group to <code>{escape_html(mask_phone(phone, bool(cfg.get('mask_phone', True))))}</code></b>\n\n"
        "Send a group link or username:\n"
        "• <code>@groupusername</code>\n• <code>https://t.me/+invitehash</code>",
    )


@router.callback_query(F.data.startswith("acct:select:"))
async def cb_select(call: CallbackQuery) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if 0 <= idx < len(sessions):
        await config_repo.update_user_config(uid, selected_phone=sessions[idx]["phone"])
        await call.answer("Set as active account ★")
    else:
        await call.answer("Not found", show_alert=True)
    await _render_account_view(call, idx)


@router.callback_query(F.data.startswith("acct:toggle:"))
async def cb_toggle(call: CallbackQuery) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if 0 <= idx < len(sessions):
        s = sessions[idx]
        new_paused = not bool(s.get("paused"))
        await sessions_repo.set_session_paused(uid, s["phone"], new_paused)
        await call.answer("Paused" if new_paused else "Resumed")
    else:
        await call.answer("Not found", show_alert=True)
    await _render_account_view(call, idx)


@router.callback_query(F.data.startswith("acct:restart:"))
async def cb_restart(call: CallbackQuery) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if 0 <= idx < len(sessions):
        await actions_repo.enqueue(uid, "restart", phone=sessions[idx]["phone"])
        await call.answer("Restart signal queued!", show_alert=True)


@router.callback_query(F.data.startswith("acct:proxy:"))
async def cb_proxy_prompt(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    idx = int(call.data.split(":")[-1])
    await state.update_data(acct_idx=idx)
    await state.set_state(AccountStates.set_proxy)
    await render_card(
        call,
        "<b>🌐 Configure Account Proxy</b>\n\n"
        "Send a proxy URL:\n"
        "• <code>socks5://user:pass@host:port</code>\n"
        "• <code>http://host:port</code>\n"
        "• <code>mtproto://host:port?secret=HEX</code>\n\n"
        "Send <code>clear</code> to remove proxy.",
    )


@router.message(AccountStates.set_proxy, F.text)
async def msg_set_proxy(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    data = await state.get_data()
    idx = int(data.get("acct_idx", 0))
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if not (0 <= idx < len(sessions)):
        await state.clear()
        await message.answer("Account not found.", reply_markup=kb.home_kb())
        return
    raw = (message.text or "").strip()
    phone = sessions[idx]["phone"]
    if raw.lower() == "clear":
        await sessions_repo.set_session_proxy(uid, phone, None)
        await state.clear()
        await message.answer("✅ Proxy cleared. Restart worker to apply.", reply_markup=kb.account_detail_kb(idx, bool(sessions[idx].get("paused"))))
        return
    if not parse_proxy_url(raw):
        await message.answer("⚠️ Invalid proxy URL format. Try again or send <code>clear</code>.")
        return
    await sessions_repo.set_session_proxy(uid, phone, raw)
    await actions_repo.enqueue(uid, "restart", phone=phone)
    await state.clear()
    await message.answer(
        f"✅ Proxy saved: <code>{escape_html(mask_proxy_url(raw))}</code>\nWorker restart queued.",
        reply_markup=kb.account_detail_kb(idx, bool(sessions[idx].get("paused"))),
    )


@router.callback_query(F.data.startswith("acct:pfp:"))
async def cb_pfp_prompt(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    idx = int(call.data.split(":")[-1])
    await state.update_data(acct_idx=idx)
    await state.set_state(AccountStates.upload_pfp)
    await render_card(call, "<b>🖼 Upload Profile Photo</b>\n\nSend the image you want to set as this account's PFP:")


@router.message(AccountStates.upload_pfp, F.photo)
async def msg_upload_pfp(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    data = await state.get_data()
    idx = int(data.get("acct_idx", 0))
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if not (0 <= idx < len(sessions)):
        await state.clear()
        return
    phone = sessions[idx]["phone"]
    stage_dir = make_user_stage_dir(get_settings().pfp_dir, uid)
    file_path = stage_dir / sanitize_filename(f"pfp_{message.message_id}.jpg")
    photo = message.photo[-1]
    await message.bot.download(photo, destination=file_path)
    await actions_repo.enqueue(uid, "setpfp", phone=phone, payload={"media_path": str(file_path)})
    await state.clear()
    await message.answer("✅ PFP queued for upload on your account.", reply_markup=kb.account_detail_kb(idx, bool(sessions[idx].get("paused"))))


@router.callback_query(F.data.startswith("acct:disc:"))
async def cb_disconnect(call: CallbackQuery) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if 0 <= idx < len(sessions):
        ph = sessions[idx]["phone"]
        await sessions_repo.disconnect_session(uid, ph)
        await logs_repo.log_event("account", f"Disconnected {mask_phone(ph)}", user_id=uid, phone=ph)
        await call.answer("Account disconnected")
    await _render_accounts_list(call)
