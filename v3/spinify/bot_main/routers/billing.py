"""Billing & Referrals router — clean plan status, promo codes, referrals & history (no manual UTR wait)."""

from __future__ import annotations

from urllib.parse import quote

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import BillingStates
from spinify.bot_main.ui import describe_plan, render_card
from spinify.core.config import get_settings
from spinify.core.security import escape_html
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import payments as payments_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import users as users_repo
from spinify.services import referrals
from spinify.services.formatting import format_dt

router = Router(name="billing")


@router.callback_query(F.data == "bill:menu")
async def cb_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer()
    plan = await plans_repo.get_plan(call.from_user.id)
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    history_rows = await payments_repo.list_user_payments(call.from_user.id, limit=1)
    pinfo = describe_plan(call.from_user.id, plan)
    text = (
        f"<b>💎 Plan & Perks</b>\n\n"
        f"<blockquote>"
        f"<b>Current Plan</b>  {escape_html(pinfo['label'])}\n"
        f"<b>Time Left</b>     {escape_html(pinfo['time_left'])}\n"
        f"<b>Expires</b>       {escape_html(format_dt(plan.get('expires_at')))}\n"
        f"<b>Group Limit</b>   <code>{prem_cap if pinfo['is_premium'] else free_cap}</code> per account"
        f"</blockquote>\n\n"
        f"<b>Free Mode Note</b>\n"
        f"Free accounts keep bio branding tag; no forced PFP change.\n\n"
        f"<b>Premium Perks</b>\n"
        f"• Up to <code>{prem_cap}</code> groups per account (Free: <code>{free_cap}</code>)\n"
        f"• Custom intervals, warm-up pacing & analytics"
    )
    await render_card(call, text, reply_markup=kb.billing_menu_kb(has_history=bool(history_rows)))


@router.callback_query(F.data == "bill:redeem")
async def cb_redeem(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(BillingStates.redeem_code)
    await render_card(call, "<b>🎟 Redeem Promo Code</b>\n\nSend your code (e.g. <code>SPN-ABCD1234</code>):")


@router.message(BillingStates.redeem_code, F.text)
async def msg_redeem(message: Message, state: FSMContext) -> None:
    await state.clear()
    ok, msg, _ = await plans_repo.redeem_code(message.from_user.id, message.text or "")
    prefix = "✅ " if ok else "❌ "
    await message.answer(f"{prefix}{escape_html(msg)}", reply_markup=kb.billing_menu_kb())


@router.callback_query(F.data == "bill:referrals")
async def cb_referrals(call: CallbackQuery) -> None:
    await call.answer()
    s = get_settings()
    stats = await users_repo.get_referral_stats(call.from_user.id)
    link = referrals.build_referral_link(stats["referral_code"])
    share_url = f"https://t.me/share/url?url={quote(link, safe='')}&text={quote('Automate Telegram ads with Spinify V3!')}"
    text = (
        f"<b>🎁 Referral Program</b>\n\n"
        f"Invite friends and earn free Premium days automatically!\n\n"
        f"<blockquote>"
        f"<b>On Connect</b>  You <b>+{s.referral_reward_days_referrer}d</b> · Friend <b>+{s.referral_reward_days_referee}d</b>\n"
        f"<b>On Upgrade</b>  You <b>+{s.referral_upgrade_bonus_days}d</b> bonus\n"
        f"<b>Invited</b>     <code>{stats['invited']}</code>  |  <b>Rewarded</b>  <code>{stats['rewarded']}</code>\n"
        f"<b>Earned</b>      <code>{stats['bonus_days']} days</code>"
        f"</blockquote>\n\n"
        f"<b>Your Link:</b>\n<code>{escape_html(link)}</code>"
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="🔗 Share Referral Link", url=share_url))
    b.row(
        InlineKeyboardButton(text="⬅️ Billing", callback_data="bill:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "bill:history")
async def cb_history(call: CallbackQuery) -> None:
    await call.answer()
    rows = await payments_repo.list_user_payments(call.from_user.id, limit=10)
    lines = [
        f"• <code>{r['record_id']}</code> ₹{r['amount_inr']:.0f} ({r['plan_type']}) — <b>{r['status']}</b>"
        for r in rows
    ]
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="⬅️ Billing", callback_data="bill:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    text = "<b>🧾 Subscription History</b>\n\n" + ("\n".join(lines) if lines else "<i>No records yet.</i>")
    await render_card(call, text, reply_markup=b.as_markup())
