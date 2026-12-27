"""Billing & Referrals router — clean text invoice (no QR), optional Razorpay, promo codes, referrals."""

from __future__ import annotations

from urllib.parse import quote

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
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
from spinify.services import payments as payment_svc
from spinify.services import referrals
from spinify.services.formatting import format_dt
from spinify.services.log_formatter import fmt_payment_event
from spinify.services.notifications import notify_log_channel, notify_owner

router = Router(name="billing")


@router.callback_query(F.data == "bill:menu")
async def cb_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer()
    plan = await plans_repo.get_plan(call.from_user.id)
    prem_cap, free_cap = await config_repo.get_effective_group_limits()
    pinfo = describe_plan(call.from_user.id, plan)
    text = (
        f"<b>💎 Billing & Subscription</b>\n\n"
        f"<blockquote>"
        f"<b>Current Plan</b>  {escape_html(pinfo['label'])}\n"
        f"<b>Time Left</b>     {escape_html(pinfo['time_left'])}\n"
        f"<b>Expires</b>       {escape_html(format_dt(plan.get('expires_at')))}\n"
        f"<b>Group Limit</b>   <code>{prem_cap if pinfo['is_premium'] else free_cap}</code> per account"
        f"</blockquote>\n\n"
        f"<b>Premium Perks</b>\n"
        f"• Up to <code>{prem_cap}</code> groups per account (Free: <code>{free_cap}</code>)\n"
        f"• Custom intervals & faster anti-ban pacing\n"
        f"• Health checks, test sends & priority support"
    )
    await render_card(call, text, reply_markup=kb.billing_menu_kb())


@router.callback_query(F.data == "bill:plans")
async def cb_plans(call: CallbackQuery) -> None:
    await call.answer()
    prem_cap, _ = await config_repo.get_effective_group_limits()
    text = (
        f"<b>🛒 Choose a Plan</b>\n\n"
        f"All Premium tiers unlock up to <code>{prem_cap}</code> groups per account, "
        f"faster scheduling, and full analytics:"
    )
    await render_card(call, text, reply_markup=kb.plans_list_kb())


@router.callback_query(F.data.startswith("bill:buy:"))
async def cb_buy(call: CallbackQuery, state: FSMContext) -> None:
    plan_key = call.data.split(":")[-1]
    s = get_settings()
    if plan_key not in s.plan_prices:
        await call.answer("Invalid plan", show_alert=True)
        return
    await call.answer("Order created")
    record, rzp_url = await payment_svc.create_order(call.from_user.id, plan_key)
    label = s.plan_labels.get(plan_key, plan_key)
    rid = record["record_id"]

    await state.update_data(pending_record_id=rid)
    rows = []
    if rzp_url:
        rows.append([InlineKeyboardButton(text="💳 Pay via Razorpay", url=rzp_url)])
    rows.append([InlineKeyboardButton(text="✅ Submit Payment Reference", callback_data=f"bill:utr:{rid}")])
    rows.append([
        InlineKeyboardButton(text="⬅️ Plans", callback_data="bill:plans"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    ])
    markup = InlineKeyboardMarkup(inline_keyboard=rows)

    upi_line = f"<b>UPI ID</b>   <code>{escape_html(s.payment_upi_id)}</code>\n" if s.payment_upi_id else ""
    contact_hint = (
        f"Send payment and tap <b>Submit Payment Reference</b> for activation."
        if (s.payment_upi_id or rzp_url)
        else f"Contact {escape_html(s.support_handle)} to complete payment, then submit your reference below."
    )
    text = (
        f"<b>🧾 Order Created — <code>{escape_html(rid)}</code></b>\n\n"
        f"<blockquote>"
        f"<b>Plan</b>     {escape_html(label)} ({record['days']} days)\n"
        f"<b>Amount</b>   <b>₹{record['amount_inr']:.0f}</b>\n"
        f"{upi_line}"
        f"<b>Status</b>   Pending verification"
        f"</blockquote>\n\n"
        f"{contact_hint}"
    )
    await render_card(call, text, reply_markup=markup)


@router.callback_query(F.data.startswith("bill:utr:"))
async def cb_utr_prompt(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    rid = call.data.split(":")[-1]
    await state.update_data(pending_record_id=rid)
    await state.set_state(BillingStates.payment_utr)
    await render_card(call, f"Send your <b>Transaction ID / UTR</b> for order <code>{escape_html(rid)}</code>:")


@router.message(BillingStates.payment_utr, F.text)
async def msg_utr(message: Message, state: FSMContext) -> None:
    utr = (message.text or "").strip()[:80]
    data = await state.get_data()
    rid = data.get("pending_record_id")
    await state.clear()
    if not rid:
        await message.answer("Order expired. Please create a new order.", reply_markup=kb.billing_menu_kb())
        return
    rec = await payments_repo.update_payment_status(rid, "pending", reference=utr)
    if not rec:
        await message.answer("Order not found. Please start a new order.", reply_markup=kb.billing_menu_kb())
        return
    card = fmt_payment_event(rid, message.from_user.id, rec["plan_type"], float(rec["amount_inr"]), "pending", utr)
    await notify_owner(card)
    await notify_log_channel(card)
    await message.answer(
        f"✅ Reference submitted for <code>{escape_html(rid)}</code>.\n"
        f"Admin has been notified and will activate your plan shortly.",
        reply_markup=kb.billing_menu_kb(),
    )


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
    text = "<b>🧾 Payment History</b>\n\n" + ("\n".join(lines) if lines else "<i>No payment records yet.</i>")
    await render_card(call, text, reply_markup=b.as_markup())
