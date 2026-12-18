"""
Redesigned inline keyboard builders for Login Bot (matching Main Bot SaaS UI).
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from config import MAIN_BOT_USERNAME, CHANNEL_USERNAME, SUPPORT_URL


def _main_bot_clean() -> str:
    return (MAIN_BOT_USERNAME or "SpinifyAdsBot").lstrip("@")


def get_login_welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Connect Account", callback_data="add_account")],
        [InlineKeyboardButton("📱 Manage Accounts", callback_data="manage_accounts")],
        [
            InlineKeyboardButton("📊 Main Bot", url=f"https://t.me/{_main_bot_clean()}"),
            InlineKeyboardButton("💬 Support", url=SUPPORT_URL),
        ],
    ])


def get_phone_input_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")],
    ])


def get_api_input_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")],
    ])


def get_confirm_phone_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Send OTP Code", callback_data="send_otp")],
        [
            InlineKeyboardButton("✏️ Edit Number", callback_data="edit_phone"),
            InlineKeyboardButton("❌ Cancel", callback_data="cancel"),
        ],
    ])


def get_otp_keypad(current_otp: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1", callback_data="otp:1"),
            InlineKeyboardButton("2", callback_data="otp:2"),
            InlineKeyboardButton("3", callback_data="otp:3"),
        ],
        [
            InlineKeyboardButton("4", callback_data="otp:4"),
            InlineKeyboardButton("5", callback_data="otp:5"),
            InlineKeyboardButton("6", callback_data="otp:6"),
        ],
        [
            InlineKeyboardButton("7", callback_data="otp:7"),
            InlineKeyboardButton("8", callback_data="otp:8"),
            InlineKeyboardButton("9", callback_data="otp:9"),
        ],
        [
            InlineKeyboardButton("⌫", callback_data="otp:back"),
            InlineKeyboardButton("0", callback_data="otp:0"),
            InlineKeyboardButton("Clear", callback_data="otp:clear"),
        ],
        [
            InlineKeyboardButton("✅ Verify & Login", callback_data="otp:submit"),
            InlineKeyboardButton("❌ Cancel", callback_data="cancel"),
        ],
    ])


def get_resend_otp_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Resend Code", callback_data="resend_otp")],
        [
            InlineKeyboardButton("✏️ Edit Number", callback_data="edit_phone"),
            InlineKeyboardButton("❌ Cancel", callback_data="cancel"),
        ],
    ])


def get_2fa_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")],
    ])


def get_success_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Open Dashboard", url=f"https://t.me/{_main_bot_clean()}?start=connected")],
        [
            InlineKeyboardButton("📱 My Accounts", callback_data="manage_accounts"),
            InlineKeyboardButton("📢 Community", url=f"https://t.me/{CHANNEL_USERNAME.lstrip('@')}"),
        ],
    ])


def get_manage_accounts_keyboard(accounts: list) -> InlineKeyboardMarkup:
    keyboard = []
    for idx, acc in enumerate(accounts):
        phone = acc.get("phone", "Unknown")
        status = "🟢" if acc.get("connected") else "🔴"
        keyboard.append([
            InlineKeyboardButton(f"{status} {phone}", callback_data=f"manage_acc_i:{idx}")
        ])
    keyboard.append([
        InlineKeyboardButton("➕ Connect New", callback_data="add_account"),
        InlineKeyboardButton("🔄 Refresh", callback_data="manage_accounts"),
    ])
    keyboard.append([
        InlineKeyboardButton("🏠 Home", callback_data="login_home"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_account_options_keyboard(idx: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Re-login", callback_data="add_account"),
            InlineKeyboardButton("🗑 Disconnect", callback_data=f"disc_acc_i:{idx}"),
        ],
        [
            InlineKeyboardButton("🔙 Accounts", callback_data="manage_accounts"),
            InlineKeyboardButton("🏠 Home", callback_data="login_home"),
        ],
    ])


def get_disconnect_confirm_keyboard(idx: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Yes, Disconnect", callback_data=f"conf_disc_i:{idx}")],
        [InlineKeyboardButton("❌ Cancel", callback_data=f"manage_acc_i:{idx}")],
    ])


def get_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Try Again", callback_data="add_account")],
        [
            InlineKeyboardButton("🏠 Home", callback_data="login_home"),
            InlineKeyboardButton("📊 Main Bot", url=f"https://t.me/{_main_bot_clean()}"),
        ],
    ])
