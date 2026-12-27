"""Login Bot handlers — phone, optional API creds, OTP keypad/text, 2FA, account manager."""

from __future__ import annotations

import logging
import re
from typing import Dict

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)
from telethon.sessions import StringSession

from spinify.bot_login import keyboards as kb
from spinify.bot_login.states import LoginStates
from spinify.core.config import get_settings
from spinify.core.security import escape_html, mask_phone
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.db.repositories import users as users_repo
from spinify.services import referrals
from spinify.services.formatting import format_time_left
from spinify.services.log_formatter import fmt_account_connected, fmt_account_disconnected
from spinify.services.notifications import notify_log_channel, notify_user
from spinify.services.proxy import resolve_telethon_proxy_kwargs

logger = logging.getLogger(__name__)
router = Router(name="login_bot")

# Ephemeral in-memory Telethon auth clients (never persisted until signed in)
_pending_clients: Dict[int, TelegramClient] = {}


async def _safe_edit(call: CallbackQuery, text: str, reply_markup=None) -> None:
    """Safely edit callback message, ignoring 'message is not modified'."""
    if not call.message:
        return
    try:
        await call.message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        try:
            await call.message.answer(text, reply_markup=reply_markup)
        except Exception as inner:
            logger.debug(f"Login _safe_edit fallback failed: {inner}")


async def _cleanup_client(user_id: int) -> None:
    client = _pending_clients.pop(user_id, None)
    if client is not None:
        try:
            await client.disconnect()
        except Exception:
            pass


async def cleanup_all_pending_clients() -> None:
    """Gracefully disconnect any in-flight OTP auth clients on shutdown."""
    for uid in list(_pending_clients.keys()):
        await _cleanup_client(uid)


def _build_auth_client(api_id: int, api_hash: str) -> TelegramClient:
    return TelegramClient(
        StringSession(),
        int(api_id),
        str(api_hash),
        device_model="Spinify Login",
        system_version="Linux 6.1",
        app_version="3.0.0",
        **resolve_telethon_proxy_kwargs(),
    )


async def _finalize_login(
    target_msg: Message,
    state: FSMContext,
    user_id: int,
    phone: str,
    client: TelegramClient,
    api_id: int,
    api_hash: str,
) -> None:
    session_str = client.session.save()
    await sessions_repo.upsert_session(
        user_id=user_id,
        phone=phone,
        session_string=session_str,
        api_id=api_id,
        api_hash=api_hash,
    )
    await _cleanup_client(user_id)
    await state.clear()

    await logs_repo.log_event("account", f"Connected account {mask_phone(phone)}", user_id=user_id, phone=phone)
    await notify_log_channel(fmt_account_connected(user_id, phone))

    # Trigger one-time referral reward on first account connection
    reward = await referrals.grant_signup_or_connect_reward(user_id)
    if reward:
        referrer_id, bonus = reward
        await notify_user(
            referrer_id,
            f"🎁 <b>Referral Reward!</b>\nYour invited user connected an account. You received <b>+{bonus} days</b> of Premium!",
        )

    plan = await plans_repo.get_plan(user_id)
    tl = format_time_left(plan.get("expires_at"))
    text = (
        f"<b>✅ Account Connected!</b>\n\n"
        f"<blockquote>"
        f"<b>Phone</b>      <code>{escape_html(mask_phone(phone))}</code>\n"
        f"<b>Plan</b>       {escape_html(str(plan.get('plan_type', 'free_trial')).replace('_', ' ').title())}\n"
        f"<b>Remaining</b>  {escape_html(tl)}"
        f"</blockquote>\n\n"
        f"Open the Main Bot to configure your groups, ads, and schedule."
    )
    await target_msg.answer(text, reply_markup=kb.home_kb())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await _cleanup_client(message.from_user.id)
    await state.clear()
    await users_repo.ensure_user(
        message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name,
        last_name=message.from_user.last_name,
    )
    sessions = await sessions_repo.get_user_sessions(message.from_user.id, connected_only=True)
    text = (
        f"<b>{escape_html(get_settings().brand_name)} — Account Login</b>\n"
        f"<i>Encrypted MTProto Session Connector</i>\n\n"
        f"<blockquote>"
        f"<b>Connected Accounts</b>  <code>{len(sessions)}</code>\n"
        f"<b>Security</b>            No passwords stored"
        f"</blockquote>\n\n"
        f"Choose an action below:"
    )
    await message.answer(text, reply_markup=kb.home_kb())


@router.callback_query(F.data == "login:home")
async def cb_home(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await _cleanup_client(call.from_user.id)
    await state.clear()
    sessions = await sessions_repo.get_user_sessions(call.from_user.id, connected_only=True)
    text = (
        f"<b>{escape_html(get_settings().brand_name)} — Account Login</b>\n\n"
        f"<blockquote><b>Connected Accounts</b>  <code>{len(sessions)}</code></blockquote>\n\n"
        f"Choose an action below:"
    )
    await _safe_edit(call, text, reply_markup=kb.home_kb())


@router.callback_query(F.data == "login:cancel")
async def cb_cancel(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer("Cancelled")
    await _cleanup_client(call.from_user.id)
    await state.clear()
    await _safe_edit(call, "Action cancelled.", reply_markup=kb.home_kb())


@router.callback_query(F.data == "login:add")
async def cb_add_account(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await _cleanup_client(call.from_user.id)
    await state.set_state(LoginStates.waiting_phone)
    await _safe_edit(
        call,
        "<b>Connect Telegram Account</b>\n\n"
        "Send your phone number in international format.\n"
        "Example: <code>+919876543210</code>",
        reply_markup=kb.cancel_kb(),
    )


@router.message(LoginStates.waiting_phone, F.text)
async def msg_phone(message: Message, state: FSMContext) -> None:
    raw = re.sub(r"[\s()-]", "", message.text or "")
    if not re.fullmatch(r"\+\d{8,15}", raw):
        await message.answer(
            "⚠️ Invalid format. Send with country code, e.g. <code>+919876543210</code>.",
            reply_markup=kb.cancel_kb(),
        )
        return
    s = get_settings()
    await state.update_data(phone=raw, api_id=s.api_id, api_hash=s.api_hash, otp="")
    await message.answer(
        f"<b>Confirm Phone Number</b>\n\n"
        f"<blockquote><code>{escape_html(raw)}</code></blockquote>\n\n"
        f"Tap <b>Send OTP</b> to continue (or attach your own API credentials).",
        reply_markup=kb.confirm_phone_kb(),
    )


@router.callback_query(F.data == "login:custom_api")
async def cb_custom_api(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(LoginStates.waiting_api_id)
    await _safe_edit(
        call,
        "<b>Custom API Credentials</b>\n\nSend your numeric <code>API_ID</code> from my.telegram.org:",
        reply_markup=kb.cancel_kb(),
    )


@router.message(LoginStates.waiting_api_id, F.text)
async def msg_api_id(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("⚠️ API_ID must be a positive number.", reply_markup=kb.cancel_kb())
        return
    await state.update_data(api_id=int(raw))
    await state.set_state(LoginStates.waiting_api_hash)
    await message.answer("Now send your <code>API_HASH</code>:", reply_markup=kb.cancel_kb())


@router.message(LoginStates.waiting_api_hash, F.text)
async def msg_api_hash(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if len(raw) < 16:
        await message.answer("⚠️ Invalid API_HASH (too short).", reply_markup=kb.cancel_kb())
        return
    await state.update_data(api_hash=raw)
    data = await state.get_data()
    await message.answer(
        f"✅ Custom API saved for <code>{escape_html(data.get('phone', ''))}</code>.\nReady to send OTP:",
        reply_markup=kb.confirm_phone_kb(),
    )


@router.callback_query(F.data.in_({"login:send_otp", "login:resend_otp"}))
async def cb_send_otp(call: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    phone = data.get("phone")
    if not phone:
        await call.answer("Session expired. Start again.", show_alert=True)
        return

    api_id = int(data.get("api_id") or get_settings().api_id or 0)
    api_hash = str(data.get("api_hash") or get_settings().api_hash or "").strip()
    if api_id <= 0 or not api_hash:
        await call.answer("Missing API_ID / API_HASH. Set Custom API first.", show_alert=True)
        return

    await call.answer("Sending OTP...")
    user_id = call.from_user.id
    await _cleanup_client(user_id)

    client = None
    try:
        client = _build_auth_client(api_id, api_hash)
        await client.connect()
        sent = await client.send_code_request(phone)
        _pending_clients[user_id] = client
        client = None  # ownership moved to _pending_clients
        await state.update_data(phone_code_hash=sent.phone_code_hash, otp="")
        await state.set_state(LoginStates.waiting_otp)
        await _safe_edit(
            call,
            f"<b>Enter Login Code</b>\n\n"
            f"Code sent to <code>{escape_html(mask_phone(phone))}</code>.\n"
            f"<blockquote>OTP: <code>_ _ _ _ _</code></blockquote>\n\n"
            f"Use the keypad below or type the digits directly.",
            reply_markup=kb.otp_keypad_kb(""),
        )
    except PhoneNumberInvalidError:
        await _safe_edit(call, "❌ Invalid phone number.", reply_markup=kb.home_kb())
        await state.clear()
    except FloodWaitError as fw:
        await _safe_edit(call, f"⏳ Rate limited by Telegram. Retry in {fw.seconds}s.", reply_markup=kb.home_kb())
    except Exception as exc:
        logger.warning(f"OTP send failed for {user_id}: {exc}")
        await _safe_edit(call, f"❌ Failed to send OTP: {escape_html(exc)}", reply_markup=kb.home_kb())
    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass


async def _attempt_sign_in(target_msg: Message, state: FSMContext, user_id: int, code: str) -> None:
    data = await state.get_data()
    phone = data.get("phone")
    pch = data.get("phone_code_hash")
    client = _pending_clients.get(user_id)
    if not client or not phone or not pch:
        await target_msg.answer("⚠️ Auth session expired. Please start again.", reply_markup=kb.home_kb())
        await state.clear()
        return

    try:
        await client.sign_in(phone=phone, code=code, phone_code_hash=pch)
        await _finalize_login(target_msg, state, user_id, phone, client, int(data["api_id"]), str(data["api_hash"]))
    except SessionPasswordNeededError:
        await state.set_state(LoginStates.waiting_2fa)
        await target_msg.answer(
            "<b>Two-Step Verification (2FA)</b>\n\n"
            "Send your Telegram cloud password.\n"
            "<i>(It is used once to sign in and never stored.)</i>",
            reply_markup=kb.cancel_kb(),
        )
    except PhoneCodeInvalidError:
        await state.update_data(otp="")
        await target_msg.answer("❌ Wrong code. Try again:", reply_markup=kb.otp_keypad_kb(""))
    except PhoneCodeExpiredError:
        await target_msg.answer("⌛ Code expired. Tap Resend:", reply_markup=kb.confirm_phone_kb())
    except Exception as exc:
        await target_msg.answer(f"❌ Sign-in failed: {escape_html(exc)}", reply_markup=kb.home_kb())
        await _cleanup_client(user_id)
        await state.clear()


@router.callback_query(LoginStates.waiting_otp, F.data.startswith("otp:"))
async def cb_otp_keypad(call: CallbackQuery, state: FSMContext) -> None:
    key = call.data.split(":", 1)[1]
    data = await state.get_data()
    otp = str(data.get("otp") or "")
    prev_otp = otp

    if key == "back":
        otp = otp[:-1]
    elif key == "clear":
        otp = ""
    elif key == "submit":
        if len(otp) < 5:
            await call.answer("Enter all 5 digits first.", show_alert=True)
            return
        await call.answer("Verifying...")
        await _attempt_sign_in(call.message, state, call.from_user.id, otp)
        return
    elif key.isdigit() and len(otp) < 6:
        otp += key

    await call.answer()
    if otp == prev_otp:
        return  # avoid redundant edit_text on empty backspace/clear or max length
    await state.update_data(otp=otp)
    masked = " ".join(otp) if otp else "_ _ _ _ _"
    await _safe_edit(
        call,
        f"<b>Enter Login Code</b>\n\n"
        f"<blockquote>OTP: <code>{masked}</code></blockquote>\n\n"
        f"Use the keypad below or type the digits directly.",
        reply_markup=kb.otp_keypad_kb(otp),
    )


@router.message(LoginStates.waiting_otp, F.text)
async def msg_otp_text(message: Message, state: FSMContext) -> None:
    digits = re.sub(r"\D", "", message.text or "")
    if len(digits) < 5:
        await message.answer("⚠️ Enter the 5-digit Telegram login code.", reply_markup=kb.otp_keypad_kb(""))
        return
    await _attempt_sign_in(message, state, message.from_user.id, digits[:6])


@router.message(LoginStates.waiting_2fa, F.text)
async def msg_2fa(message: Message, state: FSMContext) -> None:
    password = message.text or ""
    try:
        await message.delete()
    except Exception:
        pass

    user_id = message.from_user.id
    client = _pending_clients.get(user_id)
    data = await state.get_data()
    if not client:
        await message.answer("⚠️ Auth session expired.", reply_markup=kb.home_kb())
        await state.clear()
        return

    try:
        await client.sign_in(password=password)
        await _finalize_login(message, state, user_id, data["phone"], client, int(data["api_id"]), str(data["api_hash"]))
    except PasswordHashInvalidError:
        await message.answer("❌ Incorrect 2FA password. Please try again.", reply_markup=kb.cancel_kb())
    except Exception as exc:
        await message.answer(f"❌ 2FA sign-in failed: {escape_html(exc)}", reply_markup=kb.home_kb())
        await _cleanup_client(user_id)
        await state.clear()


async def _render_manage(call: CallbackQuery) -> None:
    sessions = await sessions_repo.get_user_sessions(call.from_user.id, connected_only=False)
    if not sessions:
        await _safe_edit(call, "No accounts linked yet.", reply_markup=kb.home_kb())
        return
    await _safe_edit(
        call,
        f"<b>Connected Accounts ({len(sessions)})</b>\n\nSelect an account to manage:",
        reply_markup=kb.manage_accounts_kb(sessions),
    )


@router.callback_query(F.data == "login:manage")
async def cb_manage(call: CallbackQuery) -> None:
    await call.answer()
    await _render_manage(call)


@router.callback_query(F.data.startswith("login:acct:"))
async def cb_acct_detail(call: CallbackQuery) -> None:
    await call.answer()
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(call.from_user.id, connected_only=False)
    if idx < 0 or idx >= len(sessions):
        await _safe_edit(call, "Account not found.", reply_markup=kb.home_kb())
        return
    s = sessions[idx]
    connected = bool(s.get("connected"))
    status = "🟢 Connected" if connected else "🔴 Disconnected"
    text = (
        f"<b>Account Details</b>\n\n"
        f"<blockquote>"
        f"<b>Phone</b>    <code>{escape_html(mask_phone(s.get('phone')))}</code>\n"
        f"<b>Status</b>   {status}\n"
        f"<b>Sent</b>     <code>{s.get('stats_success', 0)}/{s.get('stats_total', 0)}</code>"
        f"</blockquote>"
    )
    await _safe_edit(call, text, reply_markup=kb.account_detail_kb(idx, connected=connected))


@router.callback_query(F.data.startswith("login:disc:"))
async def cb_disc_confirm(call: CallbackQuery) -> None:
    await call.answer()
    idx = int(call.data.split(":")[-1])
    await _safe_edit(
        call,
        "<b>Confirm Disconnect</b>\n\nAre you sure you want to unlink this account?",
        reply_markup=kb.confirm_disconnect_kb(idx),
    )


@router.callback_query(F.data.startswith("login:disc_yes:"))
async def cb_disc_yes(call: CallbackQuery) -> None:
    idx = int(call.data.split(":")[-1])
    sessions = await sessions_repo.get_user_sessions(call.from_user.id, connected_only=False)
    if 0 <= idx < len(sessions):
        phone = sessions[idx]["phone"]
        await sessions_repo.disconnect_session(call.from_user.id, phone)
        await logs_repo.log_event("account", f"Disconnected {mask_phone(phone)}", user_id=call.from_user.id, phone=phone)
        await notify_log_channel(fmt_account_disconnected(call.from_user.id, phone))
        await call.answer("Account disconnected")
    else:
        await call.answer("Account not found", show_alert=True)
    await _render_manage(call)
