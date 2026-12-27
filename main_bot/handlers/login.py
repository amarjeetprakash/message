"""
Embedded Telegram account login flow inside Main Bot (phone → OTP → 2FA).
Uses global API_ID / API_HASH from config.py — no separate Login Bot required.
"""

import logging
import re
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes, ConversationHandler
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

from config import API_HASH, API_ID
from db.models import create_session, create_user, get_plan
from main_bot.utils.ui import render_screen, safe_answer
from shared.utils import build_connection_success_text, escape_markdown, get_telegram_client_kwargs

logger = logging.getLogger(__name__)

WAITING_LOGIN_PHONE = 90
WAITING_LOGIN_OTP = 91
WAITING_LOGIN_2FA = 92

_pending_logins: dict[int, dict] = {}


def _otp_display(buf: str) -> str:
    slots = 6 if len(buf) > 5 else 5
    return " ".join(buf[i] if i < len(buf) else "_" for i in range(slots))


def _phone_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Send OTP Code", callback_data="mlogin_send_otp")],
        [
            InlineKeyboardButton("✏️ Edit Number", callback_data="mlogin_edit_phone"),
            InlineKeyboardButton("❌ Cancel", callback_data="mlogin_cancel"),
        ],
    ])


def _otp_keypad_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1", callback_data="mlotp:1"),
            InlineKeyboardButton("2", callback_data="mlotp:2"),
            InlineKeyboardButton("3", callback_data="mlotp:3"),
        ],
        [
            InlineKeyboardButton("4", callback_data="mlotp:4"),
            InlineKeyboardButton("5", callback_data="mlotp:5"),
            InlineKeyboardButton("6", callback_data="mlotp:6"),
        ],
        [
            InlineKeyboardButton("7", callback_data="mlotp:7"),
            InlineKeyboardButton("8", callback_data="mlotp:8"),
            InlineKeyboardButton("9", callback_data="mlotp:9"),
        ],
        [
            InlineKeyboardButton("⌫", callback_data="mlotp:back"),
            InlineKeyboardButton("0", callback_data="mlotp:0"),
            InlineKeyboardButton("Clear", callback_data="mlotp:clear"),
        ],
        [
            InlineKeyboardButton("✅ Verify & Login", callback_data="mlotp:submit"),
            InlineKeyboardButton("❌ Cancel", callback_data="mlogin_cancel"),
        ],
    ])


def _cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("❌ Cancel", callback_data="mlogin_cancel")]])


def _success_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📊 Dashboard", callback_data="dashboard"),
            InlineKeyboardButton("📱 My Accounts", callback_data="accounts_list"),
        ],
        [InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])


async def _cleanup_pending(user_id: int) -> None:
    data = _pending_logins.pop(user_id, None)
    if data and data.get("client"):
        try:
            await data["client"].disconnect()
        except Exception:
            pass


def _normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", (raw or "").strip())
    if cleaned and not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) < 7 or len(digits) > 15:
        return ""
    return "+" + digits


async def login_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Entry point for connecting a Telegram account directly inside Main Bot."""
    query = update.callback_query
    user_id = update.effective_user.id
    await _cleanup_pending(user_id)
    context.user_data.pop("mlogin_phone", None)
    context.user_data.pop("mlogin_otp", None)
    if query:
        await safe_answer(query)

    text = (
        "➕ *Connect Telegram Account*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Enter your phone number with country code:\n"
        "`+919876543210`\n\n"
        "🔒 Encrypted session · Disconnect anytime"
    )
    await render_screen(update, text, reply_markup=_cancel_kb())
    return WAITING_LOGIN_PHONE


async def receive_login_phone(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg:
        return WAITING_LOGIN_PHONE

    raw = msg.contact.phone_number if msg.contact else (msg.text or "")
    phone = _normalize_phone(raw)
    if not phone:
        await msg.reply_text(
            "❌ Invalid phone number.\nPlease include your country code, e.g. `+919876543210`.",
            parse_mode="Markdown",
            reply_markup=_cancel_kb(),
        )
        return WAITING_LOGIN_PHONE

    context.user_data["mlogin_phone"] = phone
    await msg.reply_text(
        f"📱 *Confirm Phone Number*\n━━━━━━━━━━━━━━━━━━\n`{phone}`\n\nTap *Send OTP Code* to continue:",
        parse_mode="Markdown",
        reply_markup=_phone_confirm_kb(),
    )
    return WAITING_LOGIN_PHONE


async def login_send_otp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    phone = context.user_data.get("mlogin_phone", "")
    if not phone:
        await safe_answer(query, "Phone number missing. Start again.", show_alert=True)
        return await login_start_callback(update, context)

    try:
        api_id = int(API_ID or 0)
    except (ValueError, TypeError):
        api_id = 0
    api_hash = str(API_HASH or "").strip()
    if api_id <= 0 or not api_hash:
        await safe_answer(query, "Server API_ID/API_HASH missing in .env", show_alert=True)
        await render_screen(
            update,
            "❌ *Server Configuration Error*\nMissing `API_ID` or `API_HASH` in `.env`.",
            reply_markup=_cancel_kb(),
        )
        return ConversationHandler.END

    await safe_answer(query, "📤 Sending OTP...")
    await _cleanup_pending(user_id)

    client = None
    try:
        client = TelegramClient(
            StringSession(),
            api_id,
            api_hash,
            device_model="Spinify Ads Bot",
            system_version="1.0",
            app_version="1.0",
            **get_telegram_client_kwargs(),
        )
        await client.connect()
        sent = await client.send_code_request(phone)
        _pending_logins[user_id] = {
            "client": client,
            "phone": phone,
            "phone_code_hash": sent.phone_code_hash,
            "api_id": api_id,
            "api_hash": api_hash,
        }
        client = None
        context.user_data["mlogin_otp"] = ""
        text = (
            "🔑 *Enter OTP Code*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📱 Phone: `{phone}`\n"
            f"🔢 OTP: `{_otp_display('')}`\n\n"
            "Tap the keypad below or **type/paste the code** 👇"
        )
        await render_screen(update, text, reply_markup=_otp_keypad_kb())
        return WAITING_LOGIN_OTP
    except PhoneNumberInvalidError:
        await render_screen(
            update,
            "❌ Invalid Telegram phone number. Please check and try again.",
            reply_markup=_phone_confirm_kb(),
        )
        return WAITING_LOGIN_PHONE
    except FloodWaitError as exc:
        await render_screen(
            update,
            f"⏳ Too many attempts. Please wait `{exc.seconds}s` and try again.",
            reply_markup=_phone_confirm_kb(),
        )
        return WAITING_LOGIN_PHONE
    except Exception as exc:
        logger.error(f"MainBot embedded OTP send failed for {user_id}: {exc}")
        await render_screen(
            update,
            f"❌ *Error Sending OTP*\n\n{escape_markdown(str(exc))}",
            reply_markup=_phone_confirm_kb(),
        )
        return WAITING_LOGIN_PHONE
    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass


async def _complete_login(update: Update, context: ContextTypes.DEFAULT_TYPE, client: TelegramClient, data: dict):
    user = update.effective_user
    user_id = user.id
    phone = data["phone"]
    session_str = client.session.save()

    await create_user(user_id, user.username, user.first_name, user.last_name)
    await create_session(user_id, phone, session_str, data["api_id"], data["api_hash"])
    plan = await get_plan(user_id)
    context.user_data["selected_phone"] = phone
    context.user_data.pop("mlogin_phone", None)
    context.user_data.pop("mlogin_otp", None)
    await _cleanup_pending(user_id)

    text = build_connection_success_text(phone, plan)
    await render_screen(update, text, reply_markup=_success_kb())
    return ConversationHandler.END


async def _verify_otp_code(update: Update, context: ContextTypes.DEFAULT_TYPE, code: str):
    user_id = update.effective_user.id
    data = _pending_logins.get(user_id)
    if not data or not data.get("client"):
        await render_screen(update, "⚠️ Login session expired. Please start again.", reply_markup=_cancel_kb())
        return ConversationHandler.END

    client: TelegramClient = data["client"]
    try:
        await client.sign_in(
            phone=data["phone"],
            code=code,
            phone_code_hash=data["phone_code_hash"],
        )
        return await _complete_login(update, context, client, data)
    except SessionPasswordNeededError:
        text = (
            "🔐 *Two-Step Verification (2FA)*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"📱 `{data['phone']}`\n\n"
            "Send your Telegram cloud password below.\n"
            "🔒 _Your password message is deleted immediately after verification._"
        )
        await render_screen(update, text, reply_markup=_cancel_kb())
        return WAITING_LOGIN_2FA
    except PhoneCodeInvalidError:
        context.user_data["mlogin_otp"] = ""
        text = (
            "❌ *Invalid OTP Code*\n"
            f"📱 Phone: `{data['phone']}`\n"
            f"🔢 OTP: `{_otp_display('')}`\n\nTry again:"
        )
        await render_screen(update, text, reply_markup=_otp_keypad_kb())
        return WAITING_LOGIN_OTP
    except PhoneCodeExpiredError:
        await _cleanup_pending(user_id)
        await render_screen(update, "⌛ *OTP Expired.* Tap Send OTP again.", reply_markup=_phone_confirm_kb())
        return WAITING_LOGIN_PHONE
    except Exception as exc:
        logger.error(f"MainBot OTP verify failed for {user_id}: {exc}")
        await render_screen(
            update,
            f"❌ *Login Error*\n{escape_markdown(str(exc))}",
            reply_markup=_cancel_kb(),
        )
        return WAITING_LOGIN_OTP


async def login_otp_keypad_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    action = (query.data or "").split(":", 1)[-1]
    buf = context.user_data.get("mlogin_otp", "")

    if action == "clear":
        buf = ""
    elif action == "back":
        buf = buf[:-1]
    elif action.isdigit() and len(buf) < 6:
        buf += action
    elif action == "submit":
        if len(buf) < 5:
            await safe_answer(query, "Enter at least 5 digits!", show_alert=True)
            return WAITING_LOGIN_OTP
        await safe_answer(query, "Verifying...")
        return await _verify_otp_code(update, context, buf)
    else:
        await safe_answer(query)
        return WAITING_LOGIN_OTP

    context.user_data["mlogin_otp"] = buf
    await safe_answer(query)
    phone = context.user_data.get("mlogin_phone", "")
    text = (
        "🔑 *Enter OTP Code*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📱 Phone: `{phone}`\n"
        f"🔢 OTP: `{_otp_display(buf)}`\n\n"
        "Tap digits below or **type/paste the code** 👇"
    )
    await render_screen(update, text, reply_markup=_otp_keypad_kb())
    return WAITING_LOGIN_OTP


async def receive_login_otp_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg:
        return WAITING_LOGIN_OTP
    digits = re.sub(r"\D", "", msg.text or "")
    if len(digits) < 5 or len(digits) > 6:
        await msg.reply_text(
            "❌ Send the 5- or 6-digit OTP code, or tap the keypad.",
            reply_markup=_otp_keypad_kb(),
        )
        return WAITING_LOGIN_OTP
    context.user_data["mlogin_otp"] = digits
    return await _verify_otp_code(update, context, digits)


async def receive_login_2fa_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user_id = update.effective_user.id
    password = (msg.text or "") if msg else ""

    # Delete password message immediately for security
    if msg:
        try:
            await msg.delete()
        except Exception:
            pass

    data = _pending_logins.get(user_id)
    if not data or not data.get("client"):
        await render_screen(update, "⚠️ Login session expired. Start again.", reply_markup=_cancel_kb())
        return ConversationHandler.END

    try:
        await data["client"].sign_in(password=password)
        return await _complete_login(update, context, data["client"], data)
    except PasswordHashInvalidError:
        await render_screen(
            update,
            "❌ *Incorrect 2FA password.* Please try again:",
            reply_markup=_cancel_kb(),
        )
        return WAITING_LOGIN_2FA
    except Exception as exc:
        logger.error(f"MainBot 2FA failed for {user_id}: {exc}")
        await render_screen(
            update,
            f"❌ *2FA Error*\n{escape_markdown(str(exc))}",
            reply_markup=_cancel_kb(),
        )
        return WAITING_LOGIN_2FA


async def login_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await _cleanup_pending(user_id)
    context.user_data.pop("mlogin_phone", None)
    context.user_data.pop("mlogin_otp", None)
    if query:
        await safe_answer(query, "Login cancelled")
    from main_bot.handlers.start import home_callback
    await home_callback(update, context)
    return ConversationHandler.END
