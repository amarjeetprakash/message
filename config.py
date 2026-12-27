"""
Configuration module for Group Message Scheduler.
Loads all settings from environment variables.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Always load .env relative to repo root (not current working directory)
load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

# ============== Bot Tokens ==============
MAIN_BOT_TOKEN = os.getenv("MAIN_BOT_TOKEN", "")
LOGIN_BOT_TOKEN = os.getenv("LOGIN_BOT_TOKEN", "")

# ============== Bot Usernames ==============
_raw_main_bot = os.getenv("MAIN_BOT_USERNAME", "SpinifyAdsBot").strip()
if not _raw_main_bot or _raw_main_bot.lstrip("@").lower() in ["automessageschedulerbot", "philobots"]:
    MAIN_BOT_USERNAME = "SpinifyAdsBot"
else:
    MAIN_BOT_USERNAME = _raw_main_bot

LOGIN_BOT_USERNAME = os.getenv("LOGIN_BOT_USERNAME", "spinifyLoginbot")

def _safe_int(value: str, default: int = 0) -> int:
    """Safely parse integer from string."""
    try:
        if not value:
            return default
        return int(value)
    except (ValueError, TypeError):
        return default

# ============== Telegram API Credentials ==============
API_ID = _safe_int(os.getenv("API_ID", "0"), 0)
API_HASH = os.getenv("API_HASH", "").strip()

# ============== Owner/Admin ==============
OWNER_ID = _safe_int(os.getenv("OWNER_ID", "0"), 0)

# ============== MongoDB ==============
MONGODB_URI = os.getenv("MONGODB_URI", "").strip()

# ============== Validation ==============
def validate_config():
    """Validate critical configuration on startup."""
    missing = []
    if not MAIN_BOT_TOKEN or "main_bot_token" in MAIN_BOT_TOKEN.lower(): 
        missing.append("MAIN_BOT_TOKEN")
    if not LOGIN_BOT_TOKEN or "login_bot_token" in LOGIN_BOT_TOKEN.lower(): 
        missing.append("LOGIN_BOT_TOKEN")
    
    # Check for missing or placeholder MongoDB URI
    if not MONGODB_URI or "username:password" in MONGODB_URI:
        missing.append("MONGODB_URI")

    # Check global Telegram MTProto credentials required by Login & Worker
    if not API_ID or API_ID <= 0:
        missing.append("API_ID")
    if not API_HASH or "your_" in API_HASH.lower():
        missing.append("API_HASH")
        
    if missing:
        import sys
        print("\n" + "!"*50)
        print(f"CRITICAL ERROR: Missing or placeholder configuration keys:\n{', '.join(missing)}")
        print("Please check your .env file.")
        print("!"*50 + "\n")
        sys.exit(1)

# Run validation
validate_config()

# ============== Channel ==============
_raw_channel = os.getenv("CHANNEL_USERNAME", "SpinifyAdsBot").strip()
if not _raw_channel or _raw_channel.lstrip("@").lower() in ["automessageschedulerbot", "philobots"]:
    CHANNEL_USERNAME = "SpinifyAdsBot"
else:
    CHANNEL_USERNAME = _raw_channel

PAYMENT_UPI_ID = os.getenv("PAYMENT_UPI_ID", "rain@slc")
SUPPORT_HANDLE = os.getenv("SUPPORT_HANDLE", "@spinify")
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/spinify")
LOG_CHANNEL_ID = _safe_int(os.getenv("LOG_CHANNEL_ID", "0"))
LOG_CHANNEL_URL = os.getenv("LOG_CHANNEL_URL", "https://t.me/spinifylogs")

DEFAULT_AUTO_JOIN_GROUP = os.getenv("DEFAULT_AUTO_JOIN_GROUP", "https://t.me/SpinifySupport")
DEFAULT_AUTO_JOIN_USERNAME = os.getenv("DEFAULT_AUTO_JOIN_USERNAME", "SpinifySupport")
DEFAULT_AD_MESSAGE = os.getenv("DEFAULT_AD_MESSAGE", "🚀 Sᴘɪɴɪꜰʏ Aᴅꜱ — 100% Fʀᴇᴇ!\n\n🤖 Uɴʟɪᴍɪᴛᴇᴅ Bᴏᴛꜱ | Aᴜᴛᴏ Rᴇᴘʟʏ & Lᴇᴀᴠᴇ ⚡ Aᴜᴛᴏ Fᴏʀᴡᴀʀᴅɪɴɢ | Cᴜꜱᴛᴏᴍ Dᴇʟᴀʏꜱ\n\n🔥 Aᴜᴛᴏᴍᴀᴛᴇ Yᴏᴜʀ Tᴇʟᴇɢʀᴀᴍ Aᴅꜱ!\n\n📩 Gᴇᴛ Sᴛᴀʀᴛᴇᴅ — Cʜᴇᴄᴋ Mʏ Bɪᴏ!")




# ============== Scheduling Rules ==============
MAX_GROUPS_PER_USER = _safe_int(os.getenv("MAX_GROUPS_PER_USER", "100"))
GROUP_GAP_SECONDS = _safe_int(os.getenv("GROUP_GAP_SECONDS", "25"))           # 25 seconds (Balanced speed boost)
MESSAGE_GAP_SECONDS = _safe_int(os.getenv("MESSAGE_GAP_SECONDS", "120"))        # 2 minutes
MIN_INTERVAL_MINUTES = _safe_int(os.getenv("MIN_INTERVAL_MINUTES", "15"))       # Minimum user interval
DEFAULT_INTERVAL_MINUTES = _safe_int(os.getenv("DEFAULT_INTERVAL_MINUTES", "15"))   # Default interval

# ============== Night Mode (IST) ==============
NIGHT_MODE_START_HOUR = 0       # 00:00 IST
NIGHT_MODE_END_HOUR = 6         # 06:00 IST
TIMEZONE = "Asia/Kolkata"

# ============== Plans ==============
PLAN_PRICES = {
    "trial": 49,      # ₹49/3 days
    "week": 99,       # ₹99/week
    "month": 399,     # ₹399/month
    "3month": 799,    # ₹799/3 months
    "6month": 1499,   # ₹1499/6 months
    "1year": 2499,    # ₹2499/1 year
}

PLAN_DURATIONS = {
    "trial": 3,       # 3 days
    "week": 7,        # 7 days
    "month": 30,      # 30 days
    "3month": 90,     # 90 days
    "6month": 180,    # 180 days
    "1year": 365,     # 365 days
}

# ============== Telegram MTProto Proxy ==============
TELEGRAM_PROXY_SERVER = os.getenv("TELEGRAM_PROXY_SERVER", "")
TELEGRAM_PROXY_PORT = _safe_int(os.getenv("TELEGRAM_PROXY_PORT", "0"))
TELEGRAM_PROXY_SECRET = os.getenv("TELEGRAM_PROXY_SECRET", "")

