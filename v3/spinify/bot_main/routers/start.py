"""Start, Smart Home (PFP card + setup checklist + 1-tap toggle), Dashboard, and channel verification."""

from __future__ import annotations

import asyncio

from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from spinify.bot_main import keyboards as kb
from spinify.bot_main.ui import (
    channel_join_kb,
    describe_plan,
    get_user_pfp_file_id,
    is_channel_member,
    render_card,
)
from spinify.bot_main.ux import compute_campaign_state, format_setup_checklist, primary_cta_spec
from spinify.core.config import get_settings
from spinify.core.security import escape_html, is_owner, mask_phone
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import drafts as drafts_repo
from spinify.db.repositories import groups as groups_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.db.repositories import users as users_repo
from spinify.services import referrals
from spinify.services.formatting import format_dt, progress_bar
from spinify.services.log_formatter import fmt_new_user
from spinify.services.notifications import notify_log_channel

router = Router(name="start")


async def _load_campaign_context(user_id: int) -> dict:
    plan, sessions, groups, cfg, ads_cache, drafts, stats_24h = await asyncio.gather(
        plans_repo.get_plan(user_id),
        sessions_repo.get_user_sessions(user_id, connected_only=True),
        groups_repo.get_user_groups(user_id),
        config_repo.get_user_config(user_id),
        actions_repo.get_ads_cache(user_id),
        drafts_repo.list_drafts(user_id),
        logs_repo.get_user_analytics(user_id, hours=24),
    )
    saved_ads_count = len((ads_cache or {}).get("ads", []))
    cs = compute_campaign_state(sessions, groups, saved_ads_count=saved_ads_count, drafts_count=len(drafts))
    return {
        "plan": plan,
        "sessions": sessions,
        "groups": groups,
        "cfg": cfg,
        "cs": cs,
        "stats_24h": stats_24h,
    }


async def _build_home_card(user_id: int, first_name: str) -> tuple[str, dict]:
    s = get_settings()
    ctx = await _load_campaign_context(user_id)
    cs = ctx["cs"]
    pinfo = describe_plan(user_id, ctx["plan"])
    stats = ctx["stats_24h"]
    cta = primary_cta_spec(cs, s.login_bot_username, origin="home")

    header = (
        f"<b>{escape_html(s.brand_name)}</b>  ·  {cs.status_badge}\n"
        f"<i>Welcome back, {escape_html(first_name or 'there')}</i>\n\n"
    )

    metrics = (
        f"<blockquote>"
        f"<b>Plan</b>      {escape_html(pinfo['label'])}\n"
        f"<b>Accounts</b>  <code>{cs.active_accounts}/{cs.connected_accounts}</code> active\n"
        f"<b>Groups</b>    <code>{cs.active_groups}/{cs.total_groups}</code> active\n"
        f"<b>Ads</b>       <code>{cs.saved_ads_count}</code> synced · <code>{cs.drafts_count}</code> draft(s)"
        f"</blockquote>"
    )

    if not cs.is_setup_complete:
        extra = f"\n\n{format_setup_checklist(cs)}"
        footer = "\n\n<i>Tap the highlighted button below for your next step.</i>"
    elif cs.stage == "running":
        rate = stats["success_rate"]
        extra = (
            f"\n\n<b>Today's Delivery</b>  {progress_bar(rate / 100, length=8)} <code>{rate}%</code>\n"
            f"<code>{stats['success']}</code> sent  ·  <code>{stats['failed']}</code> failed  ·  <code>{stats['flood']}</code> flood"
        )
        footer = "\n\n<i>Choose a workspace or pause in one tap below.</i>"
    else:
        extra = "\n\n<i>Your campaign is ready — tap Start Campaign to resume sending.</i>"
        footer = ""

    return header + metrics + extra + footer, cta


async def _send_home_with_pfp(target: Message | CallbackQuery, user_id: int, first_name: str) -> None:
    text, cta = await _build_home_card(user_id, first_name)
    markup = kb.home_kb(is_admin=is_owner(user_id), primary_cta=cta)
    pfp = await get_user_pfp_file_id(target.bot, user_id)

    if isinstance(target, CallbackQuery):
        if target.message and target.message.photo:
            await render_card(target, text, reply_markup=markup)
            return
        if pfp and target.message:
            try:
                await target.message.answer_photo(photo=pfp, caption=text, reply_markup=markup)
                await target.message.delete()
                return
            except Exception:
                pass
        await render_card(target, text, reply_markup=markup)
        return

    if pfp:
        try:
            await target.answer_photo(photo=pfp, caption=text, reply_markup=markup)
            return
        except Exception:
            pass
    await target.answer(text, reply_markup=markup)


async def _render_dashboard(call: CallbackQuery) -> None:
    s = get_settings()
    uid = call.from_user.id
    ctx = await _load_campaign_context(uid)
    cs = ctx["cs"]
    cfg = ctx["cfg"]
    sessions = ctx["sessions"]
    stats = ctx["stats_24h"]
    pinfo = describe_plan(uid, ctx["plan"])
    cta = primary_cta_spec(cs, s.login_bot_username, origin="dash")

    mask = bool(cfg.get("mask_phone", True))
    sel = cfg.get("selected_phone") or (sessions[0]["phone"] if sessions else None)
    last_active = max((x.get("last_active_at") for x in sessions if x.get("last_active_at")), default=None)
    total_life = sum(int(x.get("stats_total", 0)) for x in sessions)
    ok_life = sum(int(x.get("stats_success", 0)) for x in sessions)
    paused_g = cs.total_groups - cs.active_groups
    rate = stats["success_rate"]

    setup_block = f"\n\n{format_setup_checklist(cs)}" if not cs.is_setup_complete else ""

    text = (
        f"<b>📊 Dashboard</b>  ·  {cs.status_badge}\n\n"
        f"<blockquote>"
        f"<b>Plan</b>          {escape_html(pinfo['label'])}\n"
        f"<b>Active Acct</b>   <code>{escape_html(mask_phone(sel, mask) if sel else 'None')}</code>\n"
        f"<b>Last Active</b>   {escape_html(format_dt(last_active, cfg.get('timezone', 'Asia/Kolkata')))}\n"
        f"<b>Schedule</b>      Every <code>{cfg.get('interval_min', 15)}m</code> · <code>{cfg.get('send_mode', 'sequential')}</code>"
        f"</blockquote>\n\n"
        f"<b>24h Delivery</b>  {progress_bar(rate / 100)} <code>{rate}%</code>\n"
        f"Sent <code>{stats['success']}</code>  ·  Failed <code>{stats['failed']}</code>  ·  Flood <code>{stats['flood']}</code>\n"
        f"<b>Groups</b>  <code>{cs.active_groups}</code> active · <code>{paused_g}</code> paused\n"
        f"<b>Lifetime</b>  <code>{ok_life} / {total_life}</code> delivered"
        f"{setup_block}"
    )
    await render_card(
        call,
        text,
        reply_markup=kb.dash_kb(primary_cta=cta, sessions=sessions, selected_phone=sel, mask=mask),
    )


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    user = message.from_user
    referrer_id = await referrals.resolve_referrer_id(command.args, user.id)
    _, is_new = await users_repo.ensure_user(
        user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        referred_by=referrer_id,
    )
    if is_new:
        await notify_log_channel(fmt_new_user(user.id, user.username, referred_by=referrer_id))

    if not await is_channel_member(message.bot, user.id):
        s = get_settings()
        await message.answer(
            f"<b>Join Required</b>\n\n"
            f"Please join <b>@{escape_html(s.channel_username)}</b> to unlock {escape_html(s.brand_name)}.",
            reply_markup=channel_join_kb(),
        )
        return

    await _send_home_with_pfp(message, user.id, user.first_name or "there")


@router.callback_query(F.data == "nav:verify_join")
async def cb_verify_join(call: CallbackQuery) -> None:
    if not await is_channel_member(call.bot, call.from_user.id):
        await call.answer("Please join the channel first!", show_alert=True)
        return
    await call.answer("Verified!")
    await _send_home_with_pfp(call, call.from_user.id, call.from_user.first_name or "there")


@router.callback_query(F.data == "nav:home")
async def cb_home(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer()
    await _send_home_with_pfp(call, call.from_user.id, call.from_user.first_name or "there")


@router.callback_query(F.data == "nav:dash")
async def cb_dashboard(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer()
    await _render_dashboard(call)


@router.callback_query(F.data.startswith("nav:dash_sel:"))
async def cb_dash_select_account(call: CallbackQuery) -> None:
    uid = call.from_user.id
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if 0 <= idx < len(sessions):
        await config_repo.update_user_config(uid, selected_phone=sessions[idx]["phone"])
        await call.answer("Switched active account ★")
    else:
        await call.answer("Account not found", show_alert=True)
    await _render_dashboard(call)


@router.callback_query(F.data.startswith("nav:campaign_toggle:"))
async def cb_campaign_toggle(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    action = parts[2]  # "start" | "pause"
    origin = parts[3] if len(parts) > 3 else "home"
    uid = call.from_user.id

    sessions = await sessions_repo.get_user_sessions(uid, connected_only=True)
    if not sessions:
        await call.answer("Connect an account first!", show_alert=True)
        return

    pause = action == "pause"
    for sess in sessions:
        await sessions_repo.set_session_paused(uid, sess["phone"], pause)

    if not pause:
        groups = await groups_repo.get_user_groups(uid)
        if groups and not any(g.get("enabled", True) for g in groups):
            await groups_repo.set_all_groups_enabled(uid, True)

    await logs_repo.log_event(
        "account",
        f"Campaign {'paused' if pause else 'started'} ({len(sessions)} account(s))",
        user_id=uid,
    )
    await call.answer("⏸ Campaign paused" if pause else "▶️ Campaign started!")

    if origin == "dash":
        await _render_dashboard(call)
    else:
        await _send_home_with_pfp(call, uid, call.from_user.first_name or "there")
