"""
Single source of truth for Spinify Ads Bot V3 configuration.

Loads and validates all environment variables via Pydantic v2.
No hardcoded secret tokens, API hashes, or owner IDs.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load .env from v3/ first, then fall back to repo root .env for seamless coexistence
_V3_ROOT = Path(__file__).resolve().parents[2]
if (_V3_ROOT / ".env").exists():
    load_dotenv(_V3_ROOT / ".env", override=False)
elif (_V3_ROOT.parent / ".env").exists():
    load_dotenv(_V3_ROOT.parent / ".env", override=False)


def _int_env(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float = 0.0) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _bool_env(name: str, default: bool = True) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


DEFAULT_PLAN_PRICES: Dict[str, int] = {
    "trial": 49,
    "week": 99,
    "month": 399,
    "3month": 799,
    "6month": 1499,
    "1year": 2499,
}

DEFAULT_PLAN_DURATIONS: Dict[str, int] = {
    "trial": 3,
    "week": 7,
    "month": 30,
    "3month": 90,
    "6month": 180,
    "1year": 365,
}

DEFAULT_PLAN_LABELS: Dict[str, str] = {
    "trial": "3-Day Trial",
    "week": "1 Week",
    "month": "1 Month",
    "3month": "3 Months",
    "6month": "6 Months",
    "1year": "1 Year",
}


class Settings(BaseModel):
    # Bot tokens & usernames
    main_bot_token: str = ""
    login_bot_token: str = ""
    main_bot_username: str = "SpinifyAdsBot"
    login_bot_username: str = "spinifyLoginbot"

    # Telegram MTProto API credentials
    api_id: int = 0
    api_hash: str = ""

    # Owner / Admin (required for admin panel)
    owner_id: int = 0

    # MongoDB
    mongodb_uri: str = ""
    mongodb_db_name: str = "spinify"

    # Redis (optional — gracefully degrades to in-memory cache)
    redis_url: str = ""

    # Branding & community
    brand_name: str = "Spinify Ads"
    channel_username: str = "SpinifyAdsBot"
    support_handle: str = "@spinify"
    support_url: str = "https://t.me/spinify"
    log_channel_id: int = 0
    log_channel_url: str = "https://t.me/spinifylogs"
    default_auto_join_group: str = "https://t.me/SpinifySupport"
    default_auto_join_username: str = "SpinifySupport"
    default_ad_message: str = (
        "🚀 Sᴘɪɴɪꜰʏ Aᴅꜱ — Automated Telegram Advertising\n\n"
        "🤖 Multi-Account | Smart Anti-Ban | Analytics\n"
        "📩 Get Started — Check My Bio!"
    )

    # Payments (UPI manual reference + optional Razorpay)
    payment_upi_id: str = ""
    payment_upi_name: str = "Spinify Ads"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""

    # Referrals
    referral_reward_days_referrer: int = 2
    referral_reward_days_referee: int = 1
    referral_upgrade_bonus_days: int = 3

    # Scheduling rules
    max_groups_per_user: int = 100
    free_max_groups: int = 10
    group_gap_seconds: int = 25
    message_gap_seconds: int = 120
    min_interval_minutes: int = 15
    default_interval_minutes: int = 15
    free_interval_minutes: int = 20
    send_jitter_min: float = 0.8
    send_jitter_max: float = 1.25

    # Night mode (slow pacing instead of full pause)
    night_mode_start_hour: int = 0
    night_mode_end_hour: int = 6
    night_mode_speed_multiplier: float = 2.5
    timezone: str = "Asia/Kolkata"

    # Worker settings
    worker_sync_interval: int = 45
    worker_max_concurrent_connects: int = 25
    worker_action_poll_interval: float = 1.0
    worker_auth_fail_max: int = 3
    worker_auth_cooldown_hours: int = 6

    # Proxy (global fallback — accounts can override individually)
    telegram_proxy_url: str = ""
    telegram_proxy_server: str = ""
    telegram_proxy_port: int = 0
    telegram_proxy_secret: str = ""

    # Storage, encryption & TLS
    session_encryption_key: str = ""
    daily_send_cap_default: int = 250
    flood_auto_pause_limit: int = 3
    data_dir: Path = Field(default_factory=lambda: _V3_ROOT / "data")
    bot_ssl_verify: bool = True
    log_level: str = "INFO"

    # Plans
    plan_prices: Dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_PLAN_PRICES))
    plan_durations: Dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_PLAN_DURATIONS))
    plan_labels: Dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_PLAN_LABELS))

    def validate_for(self, service: str) -> None:
        """Validate only the settings required for a specific service."""
        missing = []
        if service in ("main_bot", "all"):
            if not self.main_bot_token or "your_" in self.main_bot_token.lower():
                missing.append("MAIN_BOT_TOKEN")
        if service in ("login_bot", "all"):
            if not self.login_bot_token or "your_" in self.login_bot_token.lower():
                missing.append("LOGIN_BOT_TOKEN")
            if not self.api_id or not self.api_hash:
                missing.extend([k for k in ("API_ID", "API_HASH") if not getattr(self, k.lower())])
        if service in ("worker", "all"):
            if not self.api_id or not self.api_hash:
                missing.extend([k for k in ("API_ID", "API_HASH") if not getattr(self, k.lower())])
        if not self.mongodb_uri or "username:password" in self.mongodb_uri:
            missing.append("MONGODB_URI")
        if missing:
            unique = ", ".join(dict.fromkeys(missing))
            raise RuntimeError(
                f"Missing required configuration for {service}: {unique}. "
                f"Copy v3/.env.example to v3/.env and set the values."
            )

    @property
    def media_staging_dir(self) -> Path:
        return self.data_dir / "ad_media"

    @property
    def pfp_dir(self) -> Path:
        return self.data_dir / "profile_photos"

    @property
    def razorpay_enabled(self) -> bool:
        return bool(self.razorpay_key_id and self.razorpay_key_secret)


def _load_settings_from_env() -> Settings:
    raw_main = os.getenv("MAIN_BOT_USERNAME", "SpinifyAdsBot").strip().lstrip("@")
    if not raw_main or raw_main.lower() in {"automessageschedulerbot", "philobots"}:
        raw_main = "SpinifyAdsBot"

    raw_chan = os.getenv("CHANNEL_USERNAME", "SpinifyAdsBot").strip().lstrip("@")
    if not raw_chan or raw_chan.lower() in {"automessageschedulerbot", "philobots"}:
        raw_chan = "SpinifyAdsBot"

    return Settings(
        main_bot_token=os.getenv("MAIN_BOT_TOKEN", "").strip(),
        login_bot_token=os.getenv("LOGIN_BOT_TOKEN", "").strip(),
        main_bot_username=raw_main,
        login_bot_username=os.getenv("LOGIN_BOT_USERNAME", "spinifyLoginbot").strip().lstrip("@"),
        api_id=_int_env("API_ID", 0),
        api_hash=os.getenv("API_HASH", "").strip(),
        owner_id=_int_env("OWNER_ID", 0),
        mongodb_uri=os.getenv("MONGODB_URI", "").strip(),
        mongodb_db_name=os.getenv("MONGODB_DB_NAME", "spinify").strip() or "spinify",
        redis_url=os.getenv("REDIS_URL", "").strip(),
        brand_name=os.getenv("BRAND_NAME", "Spinify Ads").strip() or "Spinify Ads",
        channel_username=raw_chan,
        support_handle=os.getenv("SUPPORT_HANDLE", "@spinify").strip(),
        support_url=os.getenv("SUPPORT_URL", "https://t.me/spinify").strip(),
        log_channel_id=_int_env("LOG_CHANNEL_ID", 0),
        log_channel_url=os.getenv("LOG_CHANNEL_URL", "https://t.me/spinifylogs").strip(),
        default_auto_join_group=os.getenv("DEFAULT_AUTO_JOIN_GROUP", "https://t.me/SpinifySupport").strip(),
        default_auto_join_username=os.getenv("DEFAULT_AUTO_JOIN_USERNAME", "SpinifySupport").strip().lstrip("@"),
        payment_upi_id=os.getenv("PAYMENT_UPI_ID", "").strip(),
        payment_upi_name=os.getenv("PAYMENT_UPI_NAME", "Spinify Ads").strip(),
        razorpay_key_id=os.getenv("RAZORPAY_KEY_ID", "").strip(),
        razorpay_key_secret=os.getenv("RAZORPAY_KEY_SECRET", "").strip(),
        referral_reward_days_referrer=_int_env("REFERRAL_REWARD_DAYS_REFERRER", 2),
        referral_reward_days_referee=_int_env("REFERRAL_REWARD_DAYS_REFEREE", 1),
        referral_upgrade_bonus_days=_int_env("REFERRAL_UPGRADE_BONUS_DAYS", 3),
        max_groups_per_user=_int_env("MAX_GROUPS_PER_USER", 100),
        free_max_groups=_int_env("FREE_MAX_GROUPS", 10),
        group_gap_seconds=max(5, _int_env("GROUP_GAP_SECONDS", 25)),
        message_gap_seconds=max(15, _int_env("MESSAGE_GAP_SECONDS", 120)),
        min_interval_minutes=max(5, _int_env("MIN_INTERVAL_MINUTES", 15)),
        default_interval_minutes=max(5, _int_env("DEFAULT_INTERVAL_MINUTES", 15)),
        free_interval_minutes=max(10, _int_env("FREE_INTERVAL_MINUTES", 20)),
        night_mode_start_hour=_int_env("NIGHT_MODE_START_HOUR", 0) % 24,
        night_mode_end_hour=_int_env("NIGHT_MODE_END_HOUR", 6) % 24,
        timezone=os.getenv("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
        worker_sync_interval=max(10, _int_env("WORKER_SYNC_INTERVAL", 45)),
        worker_max_concurrent_connects=max(1, _int_env("WORKER_MAX_CONCURRENT_CONNECTS", 25)),
        worker_action_poll_interval=max(0.5, _float_env("WORKER_ACTION_POLL_INTERVAL", 1.0)),
        worker_auth_fail_max=max(1, _int_env("WORKER_AUTH_FAIL_MAX", 3)),
        worker_auth_cooldown_hours=max(1, _int_env("WORKER_AUTH_COOLDOWN_HOURS", 6)),
        telegram_proxy_url=os.getenv("TELEGRAM_PROXY_URL", "").strip(),
        telegram_proxy_server=os.getenv("TELEGRAM_PROXY_SERVER", "").strip(),
        telegram_proxy_port=_int_env("TELEGRAM_PROXY_PORT", 0),
        telegram_proxy_secret=os.getenv("TELEGRAM_PROXY_SECRET", "").strip(),
        session_encryption_key=os.getenv("SESSION_ENCRYPTION_KEY", "").strip(),
        daily_send_cap_default=max(0, _int_env("DAILY_SEND_CAP_DEFAULT", 250)),
        flood_auto_pause_limit=max(1, _int_env("FLOOD_AUTO_PAUSE_LIMIT", 3)),
        bot_ssl_verify=_bool_env("BOT_SSL_VERIFY", True),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return _load_settings_from_env()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
