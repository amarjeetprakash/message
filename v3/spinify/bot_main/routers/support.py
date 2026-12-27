"""Help & Support router — quick tour, FAQ, and support ticket system."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import SupportStates
from spinify.bot_main.ui import render_card
from spinify.core.security import escape_html
from spinify.db.repositories import tickets as tickets_repo
from spinify.services.notifications import notify_owner

router = Router(name="support")


@router.callback_query(F.data == "sup:menu")
async def cb_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await call.answer()
    await render_card(call, "<b>🆘 Help & Support</b>\n\nChoose a guide or open a support ticket:", reply_markup=kb.support_menu_kb())


@router.callback_query(F.data == "sup:tour")
async def cb_tour(call: CallbackQuery) -> None:
    await call.answer()
    text = (
        "<b>📖 Quick Start Tour</b>\n\n"
        "<b>1. Connect Account</b> — Open Login Bot, enter phone, verify OTP/2FA.\n"
        "<b>2. Add Groups</b> — Use My Groups → Add Group or Bulk Import.\n"
        "<b>3. Create Ad</b> — Use My Ads → Create Ad (supports media & Small Caps).\n"
        "<b>4. Tune Safety</b> — In Settings, keep Warm-up ON for new accounts.\n"
        "<b>5. Monitor</b> — Track delivery rate & FloodWaits in Analytics."
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Support", callback_data="sup:menu"))
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "sup:faq")
async def cb_faq(call: CallbackQuery) -> None:
    await call.answer()
    text = (
        "<b>❓ Frequently Asked Questions</b>\n\n"
        "<b>Q: Are passwords stored?</b>\nNo. Only your Telethon session string is saved.\n\n"
        "<b>Q: What happens on FloodWait?</b>\nThe V3 anti-ban engine backs off automatically with adaptive decay.\n\n"
        "<b>Q: Can I use a proxy per account?</b>\nYes! Go to My Accounts → Account → Set Proxy.\n\n"
        "<b>Q: How do referrals work?</b>\nShare your link from Billing → Referrals to earn bonus days."
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="⬅️ Support", callback_data="sup:menu"))
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data == "sup:new")
async def cb_new(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(SupportStates.ticket_subject)
    await render_card(call, "<b>🆕 Open Support Ticket</b>\n\nSend a short subject line:")


@router.message(SupportStates.ticket_subject, F.text)
async def msg_subject(message: Message, state: FSMContext) -> None:
    await state.update_data(subject=(message.text or "").strip()[:120])
    await state.set_state(SupportStates.ticket_message)
    await message.answer("Now describe your issue in detail:")


@router.message(SupportStates.ticket_message, F.text)
async def msg_body(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    tkt = await tickets_repo.create_ticket(
        user_id=message.from_user.id,
        subject=data.get("subject", "Support"),
        message=message.text or "",
        username=message.from_user.username,
    )
    await state.clear()
    await notify_owner(
        f"<b>🎫 New Ticket {tkt['ticket_id']}</b>\n"
        f"From: <code>{message.from_user.id}</code>\n"
        f"Subject: {escape_html(tkt['subject'])}"
    )
    await message.answer(
        f"✅ Ticket <code>{tkt['ticket_id']}</code> opened. Our team will reply here soon.",
        reply_markup=kb.support_menu_kb(),
    )


@router.callback_query(F.data == "sup:list")
async def cb_list(call: CallbackQuery) -> None:
    await call.answer()
    total, rows = await tickets_repo.list_user_tickets(call.from_user.id, limit=8)
    b = InlineKeyboardBuilder()
    for t in rows:
        b.row(InlineKeyboardButton(text=f"[{t['status']}] {t['ticket_id']} — {t['subject'][:20]}", callback_data=f"sup:view:{t['ticket_id']}"))
    b.row(InlineKeyboardButton(text="⬅️ Support", callback_data="sup:menu"))
    await render_card(call, f"<b>📂 My Tickets ({total})</b>", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("sup:view:"))
async def cb_view(call: CallbackQuery) -> None:
    await call.answer()
    tid = call.data.split(":")[-1]
    t = await tickets_repo.get_ticket(tid, user_id=call.from_user.id)
    if not t:
        await render_card(call, "Ticket not found.", reply_markup=kb.support_menu_kb())
        return
    replies = "\n".join(f"• <b>{r['role'].title()}:</b> {escape_html(r['text'])}" for r in t.get("replies", [])[-5:])
    text = (
        f"<b>🎫 {t['ticket_id']}</b> [{t['status']}]\n"
        f"<b>{escape_html(t['subject'])}</b>\n\n"
        f"<blockquote>{escape_html(t['message'])}</blockquote>"
        + (f"\n\n<b>Replies:</b>\n{replies}" if replies else "")
    )
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="💬 Reply", callback_data=f"sup:reply:{tid}"))
    b.row(InlineKeyboardButton(text="⬅️ My Tickets", callback_data="sup:list"))
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("sup:reply:"))
async def cb_reply_prompt(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.update_data(reply_tid=call.data.split(":")[-1])
    await state.set_state(SupportStates.ticket_reply)
    await render_card(call, "Send your reply:")


@router.message(SupportStates.ticket_reply, F.text)
async def msg_reply(message: Message, state: FSMContext) -> None:
    tid = (await state.get_data()).get("reply_tid")
    await state.clear()
    if tid:
        await tickets_repo.add_reply(tid, "user", message.from_user.id, message.text or "")
        await notify_owner(f"💬 User replied on ticket <code>{tid}</code>")
    await message.answer("✅ Reply added.", reply_markup=kb.support_menu_kb())
