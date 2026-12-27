"""Login Bot inline keyboards."""

from __future__ import annotations

from typing import List

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.core.config import get_settings
from spinify.core.security import mask_phone


def home_kb() -> InlineKeyboardMarkup:
    s = get_settings()
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="➕ Connect Account", callback_data="login:add"))
    b.row(InlineKeyboardButton(text="📱 Manage Accounts", callback_data="login:manage"))
    b.row(InlineKeyboardButton(text="🚀 Open Main Bot", url=f"https://t.me/{s.main_bot_username}"))
    return b.as_markup()


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✖️ Cancel", callback_data="login:cancel")],
    ])


def confirm_phone_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="📨 Send OTP", callback_data="login:send_otp"),
        InlineKeyboardButton(text="🔑 Custom API", callback_data="login:custom_api"),
    )
    b.row(
        InlineKeyboardButton(text="✏️ Edit Phone", callback_data="login:add"),
        InlineKeyboardButton(text="✖️ Cancel", callback_data="login:cancel"),
    )
    return b.as_markup()


def otp_keypad_kb(entered: str = "") -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for row in (("1", "2", "3"), ("4", "5", "6"), ("7", "8", "9")):
        b.row(*[InlineKeyboardButton(text=d, callback_data=f"otp:{d}") for d in row])
    b.row(
        InlineKeyboardButton(text="⌫", callback_data="otp:back"),
        InlineKeyboardButton(text="0", callback_data="otp:0"),
        InlineKeyboardButton(text="🗑", callback_data="otp:clear"),
    )
    b.row(
        InlineKeyboardButton(text="✅ Verify", callback_data="otp:submit"),
        InlineKeyboardButton(text="🔄 Resend", callback_data="login:resend_otp"),
    )
    b.row(InlineKeyboardButton(text="✖️ Cancel", callback_data="login:cancel"))
    return b.as_markup()


def manage_accounts_kb(sessions: List[dict]) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    for idx, sess in enumerate(sessions):
        label = mask_phone(sess.get("phone"), enabled=True)
        status = "🟢" if sess.get("connected") else "🔴"
        b.row(InlineKeyboardButton(text=f"{status} {label}", callback_data=f"login:acct:{idx}"))
    b.row(
        InlineKeyboardButton(text="➕ Add New", callback_data="login:add"),
        InlineKeyboardButton(text="🏠 Home", callback_data="login:home"),
    )
    return b.as_markup()


def account_detail_kb(idx: int, connected: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if connected:
        b.row(InlineKeyboardButton(text="🔌 Disconnect", callback_data=f"login:disc:{idx}"))
    else:
        b.row(InlineKeyboardButton(text="🔄 Reconnect Account", callback_data="login:add"))
    b.row(
        InlineKeyboardButton(text="⬅️ Back", callback_data="login:manage"),
        InlineKeyboardButton(text="🏠 Home", callback_data="login:home"),
    )
    return b.as_markup()


def confirm_disconnect_kb(idx: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="✅ Yes, Disconnect", callback_data=f"login:disc_yes:{idx}"),
        InlineKeyboardButton(text="✖️ Keep", callback_data=f"login:acct:{idx}"),
    )
    return b.as_markup()
