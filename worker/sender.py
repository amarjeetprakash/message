"""
Per-user sender logic for the Worker service.
Uses per-user API credentials stored in session.
"""

import logging
import asyncio
import random
import re
from datetime import datetime, timedelta
from typing import Optional, List, Any, Dict

from telethon import TelegramClient, events, utils
from telethon.sessions import StringSession
from telethon.errors import (
    FloodWaitError,
    PeerFloodError,
    ChatWriteForbiddenError,
    ChannelPrivateError,
    ChatAdminRequiredError,
    UserBannedInChannelError,
    InputUserDeactivatedError,
    RPCError,
    MultiError,
    ChannelInvalidError,
    UsernameNotOccupiedError,
    UsernameInvalidError,
    InviteHashExpiredError,
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    SessionPasswordNeededError
)
from telethon.tl.types import InputPeerSelf, InputUserSelf, MessageService
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.functions.account import UpdateProfileRequest

from config import (
    GROUP_GAP_SECONDS, MESSAGE_GAP_SECONDS, DEFAULT_INTERVAL_MINUTES,
    MIN_INTERVAL_MINUTES, OWNER_ID, MAX_GROUPS_PER_USER, MAIN_BOT_USERNAME,
    DEFAULT_AUTO_JOIN_USERNAME, DEFAULT_AD_MESSAGE
)
from db.models import (
    get_session, get_user_groups, get_user_config,
    update_last_saved_id, update_current_msg_index,
    is_plan_active, log_send as db_log_send, remove_group, toggle_group,
    update_session_activity, get_all_user_sessions,
    mark_session_auth_failed, mark_session_disabled, reset_session_auth_fails
)
from models.group import mark_group_failing, clear_group_fail, remove_stale_failing_groups, ensure_default_group

from models.ad_sequence import get_next_ad_sequence_number
from worker.utils import (
    is_night_mode, seconds_until_morning, format_time_remaining,
    UserLogAdapter, send_central_log_return_id, edit_central_log,
    build_progress_bar_report
)
from shared.telegram_error_mapper import map_telegram_error
from shared.utils import get_telegram_client_kwargs
active_senders = {}
all_active_senders = {}  # {(user_id, phone): UserSender} — tracks every multi-account sender
_group_cmd_dedupe = set()  # {(chat_id, message_id)} — prevents duplicate fan-out

from worker.commands import process_command  # Owner-only .dot commands


class _CaptureMessageProxy:
    """
    Captures each account's command reply without spamming the group.
    Returns self from reply()/edit() so chained calls never crash with NoneType errors.
    """

    def __init__(self, msg):
        self._msg = msg
        self.replies = []

    def __getattr__(self, name):
        return getattr(self._msg, name)

    async def reply(self, text="", *args, **kwargs):
        self.replies.append(str(text).strip())
        return self

    async def edit(self, text="", *args, **kwargs):
        if self.replies:
            self.replies[-1] = str(text).strip()
        else:
            self.replies.append(str(text).strip())
        return self

    async def delete(self, *args, **kwargs):
        return None


# User-wide DB/settings commands: run ONCE per unique bot user_id in bulk
# User-wide SETTINGS commands ONLY: apply once per unique bot user_id in bulk.
# NEVER include ad/group commands here — every user's ads and groups stay 100% isolated!
_USER_WIDE_BULK_CMDS = {
    ".interval", ".gap", ".delay", ".shuffle", ".copymode", ".sendmode",
    ".responder", ".pause", ".stop", ".resume", ".unpause", ".start",
    ".pauseall", ".resumeall", ".free", ".addplan",
    ".checkbrand", ".userstatus",
}
# Personal ads & groups commands: STRICTLY scoped to OWNER's own account(s) only!
# Never broadcast across other users so owner ads/groups NEVER mix with or overwrite users' sets.
_OWNER_PERSONAL_CMDS = {
    ".setads", ".setad", ".addad", ".ad",
    ".remove", ".rmad", ".delad", ".deletead", ".delads", ".rmads",
    ".clearads", ".clearall", ".wipeall",
    ".addgroup", ".rmgroup", ".rmpaused", ".clear",
    ".import", ".importgroups", ".export", ".exportgroups",
    ".join", ".joinfolder", ".addlist", ".addfolder", ".folders",
    ".show", ".groups", ".undo", ".setpfp", ".setpic",
}
# Global single-shot commands: run ONCE total even when many accounts are connected
_GLOBAL_ONCE_CMDS = {".nightmode", ".setallpfp"}


async def broadcast_owner_group_command(origin_sender, event_message) -> int:
    """
    When OWNER_ID types a .dot command in a group:
      - Personal ad/group commands (.setads, .clearads, .addgroup, .join, .clear, .undo, ...):
        run STRICTLY on OWNER_ID's own account(s) ONLY — never affect other users' ads or groups!
      - Global commands (.nightmode, .setallpfp): once total
      - User-wide settings (.interval, .gap, .shuffle, .copymode, .sendmode, .pauseall, ...):
        once per unique user_id
      - Explicit targeted commands (.tag <id>, .tags <id>, or reply): only that target user
      - Account-level checks/tags (.tag, .tags, .clean, .health, .check, .restart, ...):
        once per connected account
    Sends a single formatted summary card to LOG_CHANNEL_ID (auto-deletes in 6s).
    """
    import html as _html
    from worker.utils import mask_phone, send_central_log_return_id, delete_central_log_after, build_command_summary_log

    chat_id = getattr(event_message, "chat_id", None)
    msg_id = getattr(event_message, "id", None)
    dedupe_key = (chat_id, msg_id)
    if dedupe_key in _group_cmd_dedupe:
        return 0
    _group_cmd_dedupe.add(dedupe_key)
    if len(_group_cmd_dedupe) > 500:
        for old_k in list(_group_cmd_dedupe)[:250]:
            _group_cmd_dedupe.discard(old_k)

    raw_text = (getattr(event_message, "text", None) or "").strip()
    parts = raw_text.split()
    cmd_name = parts[0].lower() if parts else ".cmd"

    # Build deduplicated list of all connected bot member senders
    seen_sessions = {}
    for k, s in list(all_active_senders.items()):
        if s and getattr(s, "client", None):
            seen_sessions[(int(getattr(s, "user_id", 0) or 0), str(getattr(s, "phone", "")))] = s
    for s in list(active_senders.values()):
        if s and getattr(s, "client", None):
            key = (int(getattr(s, "user_id", 0) or 0), str(getattr(s, "phone", "")))
            seen_sessions.setdefault(key, s)
    targets = list(seen_sessions.values()) or ([origin_sender] if origin_sender else [])

    # If owner passes an explicit user_id (e.g. '.tag 12345') or replies to a specific user with .tag/.tags,
    # target ONLY that specific user's connected account(s).
    explicit_uid = None
    if cmd_name in (".tag", ".tags"):
        if len(parts) > 1 and parts[1].lstrip("-").isdigit():
            explicit_uid = int(parts[1])
        else:
            try:
                if getattr(event_message, "is_reply", False):
                    replied = await event_message.get_reply_message()
                    rep_uid = getattr(replied, "sender_id", None)
                    if rep_uid and int(rep_uid) > 0:
                        explicit_uid = int(rep_uid)
            except Exception:
                pass
    if explicit_uid is not None:
        targets = [t for t in targets if int(getattr(t, "user_id", 0) or 0) == explicit_uid]
    elif cmd_name in _OWNER_PERSONAL_CMDS:
        # Strictly isolate personal ads/groups commands to OWNER_ID's own account(s) only!
        targets = [t for t in targets if OWNER_ID and int(getattr(t, "user_id", 0) or 0) == int(OWNER_ID)]
    elif cmd_name in _GLOBAL_ONCE_CMDS and targets:
        targets = [origin_sender if (origin_sender and origin_sender in targets) else targets[0]]
    elif cmd_name in _USER_WIDE_BULK_CMDS and targets:
        # Deduplicate to exactly ONE execution per unique bot user_id
        unique_by_user = {}
        for t in targets:
            uid = int(getattr(t, "user_id", 0) or 0)
            if uid not in unique_by_user:
                unique_by_user[uid] = t
        targets = list(unique_by_user.values())

    ok_cnt, skip_cnt, fail_cnt = 0, 0, 0
    lines = []

    if explicit_uid is not None and not targets:
        fail_cnt = 1
        lines.append(f"❌ <code>{_html.escape(str(explicit_uid))}</code> — account not connected")
    elif cmd_name in _OWNER_PERSONAL_CMDS and not targets:
        skip_cnt = 1
        lines.append(f"⚪ <code>{_html.escape(cmd_name)}</code> — owner account not connected (other users protected)")

    def _clean_detail(raw: str) -> str:
        cleaned = re.sub(r"[`*_]+", "", (raw or "").replace("\n", " ")).strip()
        cleaned = re.sub(r"^[✅⚪❌🟢🟡🔴]\s*", "", cleaned).strip()
        return cleaned[:85] or "Executed"

    for target in targets:
        if not target or not getattr(target, "client", None):
            continue
        label = f"{target.user_id} ({mask_phone(getattr(target, 'phone', ''))})"
        if not target.client.is_connected():
            fail_cnt += 1
            lines.append(f"❌ <code>{_html.escape(label)}</code> — disconnected")
            continue

        proxy = _CaptureMessageProxy(event_message)
        try:
            handled = await process_command(
                target.client,
                target.user_id,
                proxy,
                sender=target,
                actor_id=OWNER_ID,
            )
            if not handled:
                skip_cnt += 1
                lines.append(f"⚪ <code>{_html.escape(label)}</code> — ignored / unknown cmd")
                continue

            raw_out = proxy.replies[-1] if proxy.replies else "Executed"
            low = raw_out.lower()
            if raw_out.startswith("❌") or "failed" in low or "error:" in low:
                icon = "❌"
                fail_cnt += 1
            elif raw_out.startswith("⚪") or "skipped" in low or "already" in low or "no name tag" in low:
                icon = "⚪"
                skip_cnt += 1
            else:
                icon = "✅"
                ok_cnt += 1
            lines.append(f"{icon} <code>{_html.escape(label)}</code> — {_html.escape(_clean_detail(raw_out))}")
        except Exception as exc:
            fail_cnt += 1
            lines.append(f"❌ <code>{_html.escape(label)}</code> — {_html.escape(str(exc)[:70])}")
            logger.warning(f"Broadcast dot-cmd failed on {label}: {exc}")

    summary = build_command_summary_log(
        cmd_name=cmd_name,
        chat_id=chat_id,
        ok_cnt=ok_cnt,
        skip_cnt=skip_cnt,
        fail_cnt=fail_cnt,
        lines=lines,
    )

    try:
        log_msg_id = await send_central_log_return_id(summary)
        if log_msg_id:
            logger.info(f"Sent owner command log card for {cmd_name} (msg_id={log_msg_id}, total={ok_cnt + skip_cnt + fail_cnt})")
            asyncio.create_task(delete_central_log_after(log_msg_id, 6))
        else:
            logger.warning(
                f"Could not deliver {cmd_name} summary to LOG_CHANNEL_ID "
                f"(check LOG_CHANNEL_ID & Main Bot admin rights in log channel)."
            )
    except Exception as log_err:
        logger.error(f"Failed to send command summary to log channel: {log_err}")

    # Auto-delete the owner's .dot command message from the group after 6 seconds
    async def _delete_cmd_later():
        await asyncio.sleep(6)
        try:
            await event_message.delete()
        except Exception:
            try:
                if origin_sender and getattr(origin_sender, "client", None) and chat_id and msg_id:
                    await origin_sender.client.delete_messages(chat_id, [msg_id])
            except Exception:
                pass

    asyncio.create_task(_delete_cmd_later())

    return ok_cnt + skip_cnt + fail_cnt

logger = logging.getLogger(__name__)
_cached_global_settings = None
_cached_global_settings_expiry = None

async def get_cached_global_settings():
    global _cached_global_settings, _cached_global_settings_expiry
    now = datetime.utcnow()
    if _cached_global_settings and _cached_global_settings_expiry and now < _cached_global_settings_expiry:
        return _cached_global_settings
        
    try:
        from db.models import get_global_settings
        settings = await get_global_settings()
        _cached_global_settings = settings
        _cached_global_settings_expiry = now + timedelta(seconds=30)
        return settings
    except Exception:
        return {
            "key": "global",
            "night_mode_force": "auto",
            "updated_at": now
        }



class AdaptiveDelayController:
    """Dynamically adjusts gaps based on FloodWait and success rates."""
    MAX_MULTIPLIER = 10.0  # Hard cap — prevents runaway wait times

    def __init__(self, base_gap: int):
        self.base_gap = base_gap
        self.multiplier = 1.0
        self.success_streak = 0
        self.last_flood_at = None

    def get_gap(self) -> int:
        """Apply adaptive multiplier and random jitter for human-like behavior."""
        # Dynamic Time-based Decay:
        # If the account has rested since the last flood wait, gradually decrease the multiplier.
        if self.last_flood_at and self.multiplier > 1.0:
            elapsed_seconds = (datetime.utcnow() - self.last_flood_at).total_seconds()
            # Every 5 minutes (300 seconds) of rest decays the excess multiplier by 15% (decay factor of 0.85)
            # This ensures that after 30-40 minutes of rest or successful sends, the multiplier returns to normal (1.0).
            decay_periods = elapsed_seconds / 300.0
            decay_factor = 0.85 ** decay_periods
            self.multiplier = max(1.0, 1.0 + (self.multiplier - 1.0) * decay_factor)

        jitter = random.uniform(0.8, 1.2)
        return int(self.base_gap * self.multiplier * jitter)

    def on_flood(self, wait_seconds: int):
        self.last_flood_at = datetime.utcnow()
        new_mult = max(self.multiplier * 1.5, (wait_seconds / self.base_gap) * 1.1)
        self.multiplier = min(new_mult, self.MAX_MULTIPLIER)  # cap applied
        self.success_streak = 0

    def on_success(self):
        self.success_streak += 1
        # Every 10 successes, slowly decrease multiplier back to 1.0
        if self.success_streak >= 10 and self.multiplier > 1.0:
            self.multiplier = max(1.0, self.multiplier * 0.9)
            self.success_streak = 0


def _get_warmup_profile(connected_at) -> tuple:
    """
    Option 4 — Account Warm-Up Ramp based on account age.
    Returns (stage_label, daily_cap, min_group_gap_seconds).
      Day 1–2  (<2d):  20 ads/day, min 45s gap
      Day 3–5  (2–5d): 50 ads/day, min 30s gap
      Day 6+   (>=6d or unknown legacy): unlimited, normal gap
    """
    if not connected_at or not isinstance(connected_at, datetime):
        return ("mature", 0, 0)
    age_days = (datetime.utcnow() - connected_at).total_seconds() / 86400.0
    if age_days < 2.0:
        return ("warmup_d1_2", 20, 45)
    if age_days < 5.0:
        return ("warmup_d3_5", 50, 30)
    return ("mature", 0, 0)


def _get_active_hours_multiplier(night_mode_active: bool) -> float:
    """
    Option 5 — Human-like Active Hours pacing multiplier (IST).
      Night mode (00:00–06:00 IST or forced on): 2.5× slower
      Shoulder hours (06:00–09:00 / 23:00–00:00 IST): 1.25× gentle pacing
      Peak hours (09:00–23:00 IST): 1.0× normal speed
    """
    if night_mode_active:
        return 2.5
    try:
        from worker.utils import IST
        hr = datetime.now(IST).hour
        if 6 <= hr < 9 or hr == 23:
            return 1.25
    except Exception:
        pass
    return 1.0


class UserSender:
    """Handles message sending for a single user using their own API credentials."""
    
    # After this many consecutive auth failures, the session is permanently disabled
    MAX_AUTH_FAILURES = 3

    def __init__(self, user_id: int, phone: str, semaphore: asyncio.Semaphore = None):
        self.user_id = user_id
        self.phone = phone
        self.client = None
        self.running = False
        # Semaphore shared across all senders — caps simultaneous Telethon connections
        self._semaphore = semaphore or asyncio.Semaphore(1)
        
        # Professional Logging with Adapter
        self.logger = UserLogAdapter(logger, {'user_id': user_id, 'phone': phone})
        self.wake_up_event = asyncio.Event()
        self.responder_cache = {}  # Cache: {sender_id: timestamp} to avoid double-replies
        self.status = "Initializing"
        self.message_counter = 0  # Track total sends in this session
        
        # Performance & Reliability state
        self.config_cache = {} # {key: (value, expiry)}
        self.last_status = ""  # Cache to prevent redundant DB writes
        self.adaptive_group_gap = AdaptiveDelayController(GROUP_GAP_SECONDS)
        self.adaptive_msg_gap = AdaptiveDelayController(MESSAGE_GAP_SECONDS)
        self.last_heartbeat = None
        self.error_streak = 0
        self.last_auto_clean_at = None
        
        # V6: Smart dialog priming — only once on startup
        self._dialogs_primed = False
        # V6: Cycle dedup — prevent double-sends on crash/restart
        self._cycle_id = None
        self._sent_this_cycle = set()  # {(msg_id, chat_id)} already sent
        # V6: PeerFlood exponential backoff tracking
        self._peer_flood_count = 0
        # V6: Cycle timing metrics
        self._cycle_start_time = None
        self._last_cycle_duration = None
        self._last_plan_log = None  # Throttling for "Plan expired" logs
        
        # Performance entity caching (Positive and Negative Cache)
        self._entity_cache = {}  # {chat_id: Entity}
        self._failed_entities = {}  # {chat_id: (timestamp, reason)}
        
        # User profile cache (to avoid leaking phone numbers in logs)
        self.first_name = ""
        self.username = ""
        self.last_global_branding_check_at = None
        self.last_branding_check_at_time = None
        self.last_branding_plan_state = None
        self._default_group_joined = False
        self.last_pause_warning_sent_at = None
        self.ads_updated = False
    
    def calculate_health_score(self) -> int:
        """Calculate account health score from 0 (Critical) to 100 (Optimal)."""
        score = 100
        score -= min(self.error_streak * 10, 60)
        last_flood = self.adaptive_group_gap.last_flood_at
        if last_flood and (datetime.utcnow() - last_flood).total_seconds() < 3600:
            score -= 25
        if getattr(self, "_peer_flood_count", 0) > 0:
            score -= min(self._peer_flood_count * 30, 50)
        return max(0, min(100, score))

    async def update_status(self, status: str):
        """Update worker status in database with throttling for smoothness."""
        if status == self.last_status:
            return
            
        self.status = status
        self.last_status = status
        
        try:
            from db.database import get_database
            db = get_database()
            await db.sessions.update_one(
                {"user_id": self.user_id, "phone": self.phone},
                {"$set": {
                    "worker_status": status, 
                    "status_updated_at": datetime.utcnow(),
                    "error_streak": self.error_streak,
                    "health_score": self.calculate_health_score(),
                    "last_flood_at": self.adaptive_group_gap.last_flood_at
                }}
            )
        except Exception:
            pass

    async def _get_cached_config(self):
        """Get user config with 5-minute TTL cache."""
        cache_key = f"config_{self.user_id}"
        cached = self.config_cache.get(cache_key)
        if cached:
            val, expiry = cached
            if datetime.utcnow() < expiry:
                return val
        
        config = await get_user_config(self.user_id)
        self.config_cache[cache_key] = (config, datetime.utcnow() + timedelta(seconds=60))
        return config

    async def _cached_is_plan_active(self):
        """Check plan status with 10-minute TTL cache."""
        cache_key = f"plan_{self.user_id}"
        cached = self.config_cache.get(cache_key)
        if cached:
            val, expiry = cached
            if datetime.utcnow() < expiry:
                return val
        
        active = await is_plan_active(self.user_id)
        self.config_cache[cache_key] = (active, datetime.utcnow() + timedelta(minutes=1))
        return active

    async def check_account_health(self, success_count: int, failed_count: int) -> tuple[bool, str]:
        """
        Check if the account health is weak.
        Returns (is_weak, reason).
        """
        # 1. Check consecutive error streak
        if self.error_streak >= 5:
            return True, f"high consecutive error streak ({self.error_streak} errors)"
            
        # 2. Check failure rate in the current cycle
        total_attempts = success_count + failed_count
        if total_attempts >= 4:
            fail_rate = failed_count / total_attempts
            if fail_rate >= 0.5:
                return True, f"high cycle failure rate ({int(fail_rate * 100)}% over {total_attempts} attempts)"
                
        return False, ""

    def select_smart_ad(self, group: dict, messages: list):
        """
        Select best ad message for a group using keyword search & top-ad prioritization.
        Matches group title/topic keywords with ad text; falls back to top primary ad.
        """
        if not messages:
            return None
        if len(messages) == 1:
            return messages[0]
            
        chat_title = (group.get("chat_title") or "").lower()
        title_words = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', chat_title))
        
        best_msg = None
        best_score = 0
        
        for msg in messages:
            text = (getattr(msg, "text", "") or "").lower()
            if not text:
                continue
            msg_words = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', text))
            common = title_words.intersection(msg_words)
            score = len(common)
            if score > best_score:
                best_score = score
                best_msg = msg
                
        if best_msg:
            return best_msg
        else:
            return messages[0]

    async def _enforce_profile_branding(self, force: bool = False):
        """Enforce name and bio rules based on plan status (Free vs Premium)."""
        try:
            from telethon.tl.functions.users import GetFullUserRequest
            from telethon.tl.functions.account import UpdateProfileRequest
            # Sync with global force check timestamp if exists
            global_settings = await get_cached_global_settings()
            force_check_at = global_settings.get("force_branding_check_at")
            if force_check_at:
                if (not self.last_global_branding_check_at) or (force_check_at > self.last_global_branding_check_at):
                    self.last_global_branding_check_at = force_check_at
                    force = True

            from models.plan import get_plan
            user_plan = await get_plan(self.user_id)
            plan_type = (user_plan.get("plan_type") or "").lower() if user_plan else ""
            is_paid_upgrade = (
                self.user_id == OWNER_ID or
                (await is_plan_active(self.user_id) and plan_type and not any(k in plan_type for k in ("free", "trial")))
            )
            
            # Throttling / Caching: If not forced and checked within last 2 hours without plan state change, skip API calls to prevent rate limits
            now = datetime.utcnow()
            if (not force and 
                self.last_branding_check_at_time and 
                (now - self.last_branding_check_at_time).total_seconds() < 7200 and 
                self.last_branding_plan_state == is_paid_upgrade):
                return True

            # Fetch current profile info
            full = await self.client(GetFullUserRequest('me'))
            me = full.users[0]
            about = full.full_user.about or ""
            
            first_name = me.first_name or ""
            last_name = me.last_name or ""
            
            enforced_bio = "Fʀᴇᴇ Aᴅs Bᴏᴛ Bʏ @SpinifyAd • Pᴏᴡᴇʀᴇᴅ Bʏ @PhiloBots"
            old_bios = [
                "Fʀᴇᴇ Aᴅs Bᴏᴛ Bʏ @SpinifyAd • Pᴏᴡᴇʀᴇᴅ Bʏ @PhiloBots",
                "Fʀᴇᴇ Aᴅs Bᴏᴛ Bʏ @SpinifyAdsBot • Pᴏᴡᴇʀᴇᴅ Bʏ @PhiloBots",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ ʙʏ @SpinifyAdsBot",
                "ᴍade easy by @automessageschedulerBot",
                "ᴍade easy by @PhiloBots",
                "ᴍade easy by @SpinifyAdsBot",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ ʙʏ @automessageschedulerBot",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ ʙʏ @PhiloBots",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ @automessageschedulerBot",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ @PhiloBots",
                "ғʀᴇᴇ ᴀᴅs ʙᴏᴛ @SpinifyAdsBot",
            ]
            
            # 1. Clean any existing promo suffixes (old or new) to restore original first & last names
            clean_first = re.sub(r'(?:◕|ϟ|⚡|\bVɪᴀ\b|\bVia\b|\bBʏ\b|\bBY\b|\bBy\b)\s*@[A-Za-z0-9_]+', '', first_name, flags=re.IGNORECASE).strip()
            clean_last = re.sub(r'(?:◕|ϟ|⚡|\bVɪᴀ\b|\bVia\b|\bBʏ\b|\bBY\b|\bBy\b)\s*@[A-Za-z0-9_]+', '', last_name, flags=re.IGNORECASE).strip()
            for old_suffix in [
                "Bʏ @PhiloBots", "Bʏ @SpinifyAdsBot", "Bʏ @SpinifyAd", "Bʏ @automessageschedulerBot",
                "BY @PhiloBots", "BY @SpinifyAdsBot", "BY @SpinifyAd", "BY @automessageschedulerBot",
                "By @PhiloBots", "By @SpinifyAdsBot", "By @SpinifyAd", "By @automessageschedulerBot",
                "◕ @PhiloBots", "◕ @SpinifyAdsBot", "◕ @automessageschedulerBot",
                "ϟ @PhiloBots", "ϟ @SpinifyAdsBot", "ϟ @automessageschedulerBot",
                "ϟ Vɪᴀ @SpinifyAdsBot", "ϟ Vɪᴀ @PhiloBots", "ϟ Vɪᴀ @automessageschedulerBot",
                "Vɪᴀ @SpinifyAdsBot", "Vɪᴀ @PhiloBots", "Vɪᴀ @automessageschedulerBot",
                "Via @SpinifyAdsBot", "Via @PhiloBots", "Via @automessageschedulerBot",
            ]:
                clean_first = clean_first.replace(old_suffix, "").strip()
                clean_last = clean_last.replace(old_suffix, "").strip()

            bot_uname = (MAIN_BOT_USERNAME or "SpinifyAdsBot").lstrip("@")
            if not bot_uname or bot_uname.lower() in ["automessageschedulerbot", "philobots"]:
                bot_uname = "SpinifyAdsBot"
            suffix = "Bʏ @SpinifyAd"

            if not is_paid_upgrade:
                # ── FREE USER ENFORCEMENT ──
                user_cfg = await self._get_cached_config()
                name_tag_exempt = bool(user_cfg.get("name_tag_exempt", False))

                # 1. Enforce name suffix for free users (unless exempted by owner .tag)
                if not name_tag_exempt:
                    new_first = clean_first or "User"
                    if clean_last:
                        new_last = f"{clean_last} {suffix}"
                    else:
                        new_last = suffix

                    if new_first != first_name or new_last != last_name:
                        self.logger.info(f"Enforcing Free Profile Name Suffix: '{new_first}' '{new_last}'")
                        await self.client(UpdateProfileRequest(first_name=new_first, last_name=new_last))

                # 2. Enforce free bio
                if enforced_bio not in about:
                    clean_bio = about
                    for ob in old_bios:
                        clean_bio = clean_bio.replace(ob, "").strip()
                    clean_bio = clean_bio.strip(" | -•")
                    
                    if clean_bio:
                        max_len = 70 - len(f" | {enforced_bio}")
                        if len(clean_bio) > max_len:
                            clean_bio = clean_bio[:max_len].strip(" | -•")
                        new_bio = f"{clean_bio} | {enforced_bio}"
                    else:
                        new_bio = enforced_bio
                        
                    if about != new_bio:
                        self.logger.info(f"Enforcing Free Bio: '{new_bio}'")
                        await self.client(UpdateProfileRequest(about=new_bio))
                
                # Promo PFP enforcement disabled per owner preference.
            else:
                # ── PREMIUM USER CLEANUP ──
                # Premium users have full freedom to change/keep their own custom profile photo, name & bio
                if clean_first != first_name or clean_last != last_name:
                    self.logger.info(f"Removing Free Name suffix for Paid Premium user: '{clean_first}' '{clean_last}'")
                    await self.client(UpdateProfileRequest(first_name=clean_first or "User", last_name=clean_last))

                clean_bio = about
                for ob in old_bios:
                    clean_bio = clean_bio.replace(ob, "").strip()
                clean_bio = clean_bio.strip(" | -•")
                
                if clean_bio != about:
                    self.logger.info(f"Removing Free Bio suffix for Premium user: '{about}' -> '{clean_bio}'")
                    await self.client(UpdateProfileRequest(about=clean_bio))

                # Premium users are allowed to keep and change their own profile photos freely.
                # No photo deletion is performed for premium accounts.

            # ── DEFAULT GROUP AUTO-JOIN FOR ALL USERS (Free & Premium) ──
            if not getattr(self, "_default_group_joined", False) or force:
                await self._ensure_default_group_autojoin()
                self._default_group_joined = True

            self.last_branding_check_at_time = datetime.utcnow()
            self.last_branding_plan_state = is_paid_upgrade
            return True
            
        except Exception as e:
            self.logger.error(f"Error enforcing/checking profile branding: {e}")
            return True

    async def _ensure_default_group_autojoin(self):
        """Ensure default group (https://t.me/SpinifySupport) is auto-joined by Telegram client and added to DB groups."""
        try:
            from telethon.tl.functions.channels import JoinChannelRequest
            default_uname = (DEFAULT_AUTO_JOIN_USERNAME or "SpinifySupport").lstrip("@")

            entity = None
            try:
                entity = await self.client.get_entity(default_uname)
            except Exception as e:
                self.logger.warning(f"Could not resolve default group @{default_uname}: {e}")

            if entity:
                chat_id = utils.get_peer_id(entity)
                chat_title = getattr(entity, 'title', None) or "Spinify Support"

                is_left = getattr(entity, 'left', None)
                if is_left is True:
                    self.logger.info(f"Auto-joining default group @{default_uname}...")
                    try:
                        await self.client(JoinChannelRequest(entity))
                        self.logger.info(f"Successfully auto-joined default group @{default_uname}!")
                    except Exception as join_err:
                        self.logger.warning(f"Failed to auto-join @{default_uname}: {join_err}")

                await ensure_default_group(
                    user_id=self.user_id,
                    phone=self.phone,
                    chat_id=chat_id,
                    chat_title=chat_title
                )
        except Exception as err:
            self.logger.warning(f"Error in _ensure_default_group_autojoin: {err}")

    async def _auto_clean_groups(self):
        """Auto-run group clean every 24 hours silently without sending messages to Saved Messages."""
        try:
            from datetime import datetime
            from models.group import clean_unusable_groups
            purged_count, remaining_active = await clean_unusable_groups(self.user_id, phone=self.phone, client=self.client)
            self.last_auto_clean_at = datetime.utcnow()
            self.logger.info(f"🧹 Auto-cleaned target groups for {self.phone}: {purged_count} purged, {remaining_active} active.")
        except Exception as e:
            self.logger.error(f"Error during auto_clean_groups: {e}")


    async def start(self):
        """Start the sender loop — semaphore only guards the short connect+auth phase."""
        self.running = True
        self.logger.info("Starting sender...")

        # ── Pre-flight: check plan status (allow free mode startup) ───────
        from db.models import is_plan_active
        if not await is_plan_active(self.user_id):
            self.logger.info(f"Plan is inactive or expired for user {self.user_id} — starting in FREE mode")

        # ── Pre-flight: validate session record exists ─────────────────────
        session_data = await get_session(self.user_id, self.phone)
        if not session_data or not session_data.get("connected"):
            self.logger.warning("No connected session record found — aborting")
            self.running = False
            return

        self.error_streak = session_data.get("error_streak", 0)
        self.connected_at = session_data.get("connected_at") or session_data.get("created_at")

        session_string = session_data.get("session_string", "")
        if len(session_string) < 50:  # Valid Telethon StringSession strings are very long
            self.logger.warning("Session string missing or too short — disabling")
            await mark_session_disabled(self.user_id, self.phone, "invalid_session_string")
            return

        api_id = session_data.get("api_id")
        api_hash = session_data.get("api_hash")

        if not api_id or not api_hash:
            self.logger.error("API ID or Hash missing from session document — disabling")
            await mark_session_disabled(self.user_id, self.phone, "missing_api_credentials")
            return

        # Build the client first (no network yet)
        self.client = TelegramClient(
            StringSession(session_string),
            api_id,
            api_hash,
            device_model="Spinify Ads Bot Worker",
            system_version="1.0",
            app_version="1.0",
            **get_telegram_client_kwargs()
        )
        self.client.phone = self.phone


        # ── Phase 1: Connect + Auth (semaphore caps simultaneous connects) ──
        # The semaphore is released as soon as auth succeeds or fails.
        # It does NOT hold during the long-running send loop.
        authorized = False
        async with self._semaphore:
            authorized = await self._connect_and_authenticate()

        if not authorized:
            if self.client:
                await self.client.disconnect()
            return

        # ── Phase 2: Run session (no semaphore — slot is already freed) ─────
        active_senders[self.user_id] = self
        all_active_senders[(self.user_id, self.phone)] = self
        try:
            await self._run_session()
        finally:
            active_senders.pop(self.user_id, None)
            all_active_senders.pop((self.user_id, self.phone), None)

    async def _connect_and_authenticate(self) -> bool:
        """
        Connect to Telegram and verify authorization.
        Returns True if authorized, False otherwise.
        Semaphore is held only during this short phase.
        """
        try:
            await self.client.connect()
        except (ConnectionError, OSError) as conn_err:
            self.logger.warning(f"Network connection failed: {conn_err}")
            return False
        except AuthKeyDuplicatedError:
            self.logger.error("🚨 CRITICAL: Session duplicated! Another instance of this bot is likely running.")
            await mark_session_disabled(self.user_id, self.phone, "auth_key_duplicated")
            return False
        except AuthKeyUnregisteredError:
            self.logger.error("🛑 CRITICAL: Account BANNED! (AuthKeyUnregisteredError)")
            await mark_session_disabled(self.user_id, self.phone, "account_banned")
            return False
        except SessionPasswordNeededError:
            self.logger.error("🔑 2FA REQUIRED: Account needs cloud password.")
            await mark_session_disabled(self.user_id, self.phone, "2fa_required")
            return False

        if not await self.client.is_user_authorized():
            fail_count = await mark_session_auth_failed(self.user_id, self.phone)
            if fail_count >= self.MAX_AUTH_FAILURES:
                self.logger.error(
                    f"Session unauthorized — {fail_count} failures. "
                    f"Permanently disabling."
                )
                await mark_session_disabled(
                    self.user_id, self.phone, f"auth_failed_{fail_count}x"
                )
            else:
                self.logger.warning(
                    f"Session unauthorized (failure {fail_count}/{self.MAX_AUTH_FAILURES}). "
                    f"Will retry after 6h cooldown."
                )
            return False

        # Authorized — reset any previous failure counts
        await reset_session_auth_fails(self.user_id, self.phone)
        self.logger.info("✅ Authorized successfully")
        
        # Populate first_name, last_name, and username
        try:
            me = await self.client.get_me()
            if me:
                self.first_name = me.first_name or ""
                self.last_name = me.last_name or ""
                self.username = me.username or ""
        except Exception as me_e:
            self.logger.warning(f"Failed to fetch profile details in get_me(): {me_e}")
        return True

    async def _run_session(self):
        """
        Register event handlers, run background tasks, and enter the send loop.
        Called AFTER the semaphore is released — runs for the entire session lifetime.
        """
        try:
            # ── PHASE 2a: REGISTER HANDLERS IMMEDIATELY ────────────────────
            # Handler 1: Outgoing messages from self (commands + new ads in Saved Messages)
            @self.client.on(events.NewMessage(outgoing=True))
            async def outgoing_handler(event):
                """Handle outgoing messages: dot commands and new ads."""
                try:
                    if not event.message:
                        return
                    
                    text = (event.message.text or "").strip()

                    # 1. Owner-only .dot commands (regular users remain button-driven)
                    if text.startswith(".") and OWNER_ID and int(self.user_id or 0) == int(OWNER_ID):
                        if event.is_group:
                            self.logger.info(f"Owner group broadcast dot-command: {text.split()[0]}")
                            n = await broadcast_owner_group_command(self, event.message)
                            self.logger.info(f"Broadcast executed across {n} connected account(s).")
                        else:
                            self.logger.info(f"Owner dot-command: {text.split()[0]}")
                            await process_command(self.client, self.user_id, event.message, sender=self, actor_id=self.user_id)
                        return

                    # 2. Handle New Ads (sent or forwarded directly to Saved Messages)
                    is_saved = False
                    me_id = getattr(self, '_my_user_id', None)
                    if me_id is not None and event.chat_id == me_id:
                        is_saved = True
                    else:
                        try:
                            chat = await event.get_chat()
                            is_saved = bool(getattr(chat, 'is_self', False))
                        except Exception:
                            pass
                        if not is_saved:
                            try:
                                me = await self.client.get_me()
                                self._my_user_id = me.id
                                is_saved = event.chat_id == me.id
                            except Exception:
                                pass
                    
                    if is_saved:
                        from shared.utils import is_system_or_command_message
                        if not is_system_or_command_message(event.message):
                            if not hasattr(self, '_active_ad_ids'):
                                self._active_ad_ids = set()
                            if getattr(event.message, 'id', None) is not None:
                                self._active_ad_ids.add(event.message.id)
                            self.logger.info("New ad detected in Saved Messages! Reloading ads real-time...")
                            self.ads_updated = True
                            self.wake_up_event.set()

                except Exception as e:
                    self.logger.error(f"Outgoing handler error: {e}")

            # Handler 2: Deleted messages (ONLY react to real Saved Messages ad deletions,
            # NOT every DM/basic-group delete where Telethon sets chat_id=None!)
            @self.client.on(events.MessageDeleted())
            async def deleted_handler(event):
                """Handle deleted messages strictly in Saved Messages."""
                try:
                    chat_id = getattr(event, 'chat_id', None)
                    deleted_ids = set(getattr(event, 'deleted_ids', None) or [])
                    active_ad_ids = getattr(self, '_active_ad_ids', set())
                    is_saved = False

                    if chat_id is not None:
                        try:
                            me_id = getattr(self, '_my_user_id', None)
                            if me_id is None:
                                me = await self.client.get_me()
                                me_id = me.id
                                self._my_user_id = me_id
                            if chat_id == me_id:
                                is_saved = True
                        except Exception:
                            pass
                    elif deleted_ids and active_ad_ids and (deleted_ids & active_ad_ids):
                        is_saved = True

                    if is_saved:
                        self.logger.info("Ad deletion detected in Saved Messages! Reloading ads real-time...")
                        self.ads_updated = True
                        self.wake_up_event.set()
                except Exception as e:
                    self.logger.error(f"Deleted handler error: {e}")

            # Handler 3: Edited messages (detect when ads are edited in Saved Messages)
            @self.client.on(events.MessageEdited(outgoing=True))
            async def edited_handler(event):
                """Handle edited messages in Saved Messages."""
                try:
                    if not event.message:
                        return
                    chat = await event.get_chat()
                    is_saved = getattr(chat, 'is_self', False)
                    if not is_saved:
                        try:
                            me = await self.client.get_me()
                            is_saved = event.chat_id == me.id
                        except Exception:
                            pass
                    if is_saved:
                        self.logger.info("Ad edit detected in Saved Messages! Reloading ads real-time...")
                        self.ads_updated = True
                        self.wake_up_event.set()
                except Exception as e:
                    self.logger.error(f"Edited handler error: {e}")

            # Handler 2: Incoming messages (auto-responder + remote commands)
            @self.client.on(events.NewMessage(incoming=True))
            async def incoming_handler(event):
                """Handle incoming messages: commands from owner + auto-responder."""
                try:
                    if not event.message or not event.message.text:
                        return
                        
                    text = event.message.text.strip()
                    sender_id = event.sender_id

                    # 1. Owner-only incoming .dot commands (group broadcasts to ALL accounts & groups)
                    if text.startswith(".") and OWNER_ID and int(sender_id or 0) == int(OWNER_ID):
                        if event.is_group:
                            self.logger.info(f"Owner remote group broadcast dot-command from {sender_id}: {text.split()[0]}")
                            await broadcast_owner_group_command(self, event.message)
                        else:
                            self.logger.info(f"Owner remote dot-command from {sender_id}: {text.split()[0]}")
                            await process_command(self.client, self.user_id, event.message, sender=self, actor_id=sender_id)
                        return

                    # 2. Handle Auto-Responder (Private messages only)
                    if event.is_private:
                        await self.handle_auto_reply(event)

                except Exception as e:
                    self.logger.error(f"Incoming handler error: {e}")

            self.logger.info("✅ Event handlers registered")

            # ── PHASE 2b: PRIME DIALOGS (once) ─────────────────────────────
            # Pre-load entity cache to prevent "Could not find entity" errors.
            # Only done once per session lifetime — not every cycle.
            try:
                self.logger.info("📂 Priming dialog cache...")
                async for dialog in self.client.iter_dialogs(limit=1000):
                    try:
                        d_peer_id = utils.get_peer_id(dialog.entity)
                        self._entity_cache[d_peer_id] = dialog.entity
                    except Exception:
                        pass
                    self._entity_cache[dialog.id] = dialog.entity
                self._dialogs_primed = True
                self.logger.info(f"✅ Dialog cache primed ({len(self._entity_cache)} entries)")
            except Exception as e:
                self.logger.warning(f"Dialog priming failed (non-fatal): {e}")

            # ── PHASE 2c: START BACKGROUND TASKS & MAIN LOOP ───────────────
            watchdog_task = asyncio.create_task(self._connection_watchdog())
            branding_task = asyncio.create_task(self._branding_enforcement_loop())
            
            # Send session started log to central channel
            try:
                from db.models import get_plan, get_user_groups
                from worker.utils import build_session_start_log, send_central_log
                
                # Fetch plan status
                plan_doc = await get_plan(self.user_id)
                plan_status = "Unknown"
                if plan_doc:
                    p_type = plan_doc.get("plan_type", "trial")
                    p_status = plan_doc.get("status", "active")
                    plan_status = f"{p_type.capitalize()} ({p_status.capitalize()})"
                
                # Fetch user groups managed by this account
                all_raw_groups = await get_user_groups(self.user_id, enabled_only=True, phone=self.phone)
                my_groups = [g for g in all_raw_groups if g.get("account_phone") == self.phone]
                
                user_label = await self.get_user_label()
                start_log = build_session_start_log(
                    user_label=user_label,
                    group_count=len(my_groups),
                    plan_status=plan_status
                )
                asyncio.create_task(send_central_log(start_log))
            except Exception as start_log_err:
                self.logger.error(f"Failed to send session start log: {start_log_err}")

            # Run the main send loop
            await self.run_loop()
            
            # Cancel tasks when main loop ends
            watchdog_task.cancel()
            branding_task.cancel()

        except Exception as e:
            self.logger.error(f"Error in session lifecycle: {e}")
        finally:
            if self.client:
                await self.client.disconnect()

    async def stop(self):
        """Stop the sender safely and cleanly close the connection."""
        self.running = False
        self.wake_up_event.set()
        if self.client:
            try:
                # Disconnect politely
                if self.client.is_connected():
                    await self.client.disconnect()
            except Exception as e:
                self.logger.error(f"Error disconnecting client on stop: {e}")
    
    
    async def handle_auto_reply(self, event):
        """Send automated reply to incoming private messages with anti-spam protections."""
        try:
            if not event.is_private:
                return

            sender = await event.get_sender()
            sender_id = event.sender_id
            
            # 1. Skip bots, deleted users, verified accounts, and self
            if not sender or getattr(sender, 'bot', False) or getattr(sender, 'deleted', False) or getattr(sender, 'verified', False):
                return
                
            me = await self.client.get_me()
            if sender_id == me.id or getattr(sender, 'is_self', False):
                return

            # 2. Skip official Telegram notification system accounts
            SYSTEM_ACCOUNTS = {777000, 42777, 1782208}
            if sender_id in SYSTEM_ACCOUNTS:
                return

            # 3. Skip dot commands and empty messages
            msg_text = (event.message.text or "").strip()
            if not msg_text or msg_text.startswith("."):
                return
            
            # 4. Check if responder is enabled
            config = await self._get_cached_config()
            if not config.get("auto_reply_enabled", False):
                return
            
            # 5. Prevent spamming (reply once every 4 hours per user)
            now = datetime.utcnow().timestamp()
            
            # A. In-memory fast check
            last_reply = self.responder_cache.get(sender_id, 0)
            if now - last_reply < 14400:  # 4 hours (14,400 seconds)
                return

            # B. Database persistent check (persists across worker restarts)
            try:
                from db.database import get_database
                db = get_database()
                cutoff = datetime.utcnow() - timedelta(hours=4)
                db_log = await db.auto_reply_logs.find_one({
                    "account_user_id": self.user_id,
                    "target_sender_id": sender_id,
                    "replied_at": {"$gte": cutoff}
                })
                if db_log:
                    self.responder_cache[sender_id] = db_log["replied_at"].timestamp()
                    return
            except Exception as db_err:
                self.logger.warning(f"Note on auto-reply DB check: {db_err}")

            # LOCK IMMEDIATELY in-memory cache to prevent race condition from rapid incoming messages!
            self.responder_cache[sender_id] = now
            
            # Persist cooldown to DB
            try:
                from db.database import get_database
                db = get_database()
                await db.auto_reply_logs.update_one(
                    {"account_user_id": self.user_id, "target_sender_id": sender_id},
                    {"$set": {"replied_at": datetime.utcnow()}},
                    upsert=True
                )
            except Exception:
                pass

            # Cache cleanup if cache size grows large
            if len(self.responder_cache) > 5000:
                self.responder_cache = {k: v for k, v in self.responder_cache.items() if now - v < 14400}
            
            is_premium = await self._cached_is_plan_active()
            reply_text = (config.get("auto_reply_text") or "").strip() if is_premium else (DEFAULT_AD_MESSAGE or "").strip()
            if not reply_text:
                return

            self.logger.info(f"Sending auto-reply to {sender_id}")
            await event.reply(reply_text)
            
        except Exception as e:
            self.logger.error(f"Auto-reply error: {e}")

    async def run_loop(self):
        """Main sender loop — V6 Powerhouse."""
        while self.running:
            try:
                # 0. Fresh config + session activity
                self.config_cache.clear()
                self.ads_updated = False
                self.wake_up_event.clear()
                self._cycle_start_time = datetime.utcnow()
                self._cycle_id = int(self._cycle_start_time.timestamp())
                self._sent_this_cycle.clear()
                self.logger.info(f"Starting new sending cycle (#{self._cycle_id})...")
                asyncio.create_task(update_session_activity(self.user_id, self.phone))
                
                # AUTO-CLEANUP & AUTO-RECOVERY
                try:
                    now_dt = datetime.utcnow()
                    if self.last_auto_clean_at is None or (now_dt - self.last_auto_clean_at).total_seconds() >= 86400:
                        await self._auto_clean_groups()
                    else:
                        removed_count = await remove_stale_failing_groups(self.user_id)
                        if removed_count > 0:
                            self.logger.info(f"🧹 Auto-cleanup: Removed {removed_count} stale failing group(s).")
                    
                    from models.group import resume_account_paused_groups
                    recovered = await resume_account_paused_groups(self.user_id)
                    if recovered > 0:
                        self.logger.info(f"🔄 Auto-recovery: Re-enabled {recovered} groups paused due to account restrictions.")
                except Exception as e:
                    self.logger.warning(f"Maintenance and recovery tasks error: {e}")
                
                # AUTO-RECOVERY: If error streak is dangerously high
                if self.error_streak >= 20:
                    cooldown = min(self.error_streak * 30, 1800)
                    self.logger.warning(f"🛑 High error streak. Cooling down for {cooldown//60}m...")
                    await self.update_status(f"Cooldown ({cooldown//60}m)")
                    await asyncio.sleep(cooldown)
                    self.error_streak = 0
                    self.config_cache.clear()
                
                # AUTO HEALTH CHECK: If error streak indicates a weak account
                is_weak, reason = await self.check_account_health(0, 0)
                if is_weak:
                    cooldown_minutes = 15
                    self.logger.warning(f"⚠️ Account health is weak at cycle start ({reason}). Taking a {cooldown_minutes}-minute break...")
                    from worker.utils import send_central_log, build_error_log
                    user_label = await self.get_user_label()
                    asyncio.create_task(send_central_log(build_error_log(
                        user_label,
                        "System Check",
                        "⚠️ ACCOUNT HEALTH WEAK",
                        f"Account is weak due to: {reason}. Taking a {cooldown_minutes}-minute safety break before starting cycle."
                    )))
                    await self.update_status(f"Health Break ({cooldown_minutes}m)")
                    await asyncio.sleep(cooldown_minutes * 60)
                    self.error_streak = 0
                    self.config_cache.clear()
                    continue
                
                # 0. Enforce profile branding (Name, Bio, and Channel join check)
                if not await self._enforce_profile_branding():
                    # If check fails (e.g. Free user not in channel), pause and wait
                    await asyncio.sleep(120)
                    continue
                
                # 0b. Option 5 — Light extra stagger (WorkerManager already staggers startup 1–15s)
                if not getattr(self, "_first_cycle_staggered", False):
                    self._first_cycle_staggered = True
                    stagger_s = random.uniform(0.5, 4.0)
                    await asyncio.sleep(stagger_s)
                    if not self.running:
                        break

                # 0c. Option 4 — Account Warm-Up Ramp (auto-protects newly connected accounts)
                warmup_stage, warmup_daily_cap, warmup_min_gap = _get_warmup_profile(getattr(self, "connected_at", None))
                if warmup_daily_cap > 0:
                    try:
                        from db.database import get_database as _get_wu_db
                        _wu_db = _get_wu_db()
                        since_24h = datetime.utcnow() - timedelta(hours=24)
                        sent_today = await _wu_db.send_logs.count_documents({
                            "user_id": self.user_id,
                            "phone": self.phone,
                            "status": "success",
                            "sent_at": {"$gte": since_24h},
                        })
                        if sent_today >= warmup_daily_cap:
                            self.logger.info(
                                f"🧊 Warm-Up ({warmup_stage}) daily cap reached ({sent_today}/{warmup_daily_cap}). Resting 30m..."
                            )
                            await self.update_status(f"Warm-Up Cap ({sent_today}/{warmup_daily_cap})")
                            await asyncio.sleep(1800)
                            continue
                    except Exception as wu_err:
                        self.logger.debug(f"Warm-up cap check skipped: {wu_err}")

                # 1. Check plan validity
                is_premium = await self._cached_is_plan_active()
                
                # 2. Option 5 — Active hours + Night Mode pacing (slows down smoothly instead of stopping)
                night_mode_active = await is_night_mode()
                night_mult = _get_active_hours_multiplier(night_mode_active)
                if night_mode_active:
                    self.logger.info("🌙 Night Mode active — slowing sending speed (2.5x).")
                elif night_mult > 1.0:
                    self.logger.info(f"🌅 Shoulder hours pacing active ({night_mult}x).")
                
                # 3. Get groups — smart assignment
                all_raw_groups = await get_user_groups(self.user_id, enabled_only=True)
                
                my_groups = [g for g in all_raw_groups if g.get("account_phone") == self.phone]
                other_groups_count = len([g for g in all_raw_groups if g.get("account_phone") and g.get("account_phone") != self.phone])
                orphan_groups = [g for g in all_raw_groups if g.get("account_phone") is None]
                
                all_sessions = await get_all_user_sessions(self.user_id)
                all_sessions.sort(key=lambda s: s["phone"])
                session_phones = [s["phone"] for s in all_sessions]
                num_accounts = len(session_phones)
                
                groups = list(my_groups)
                if orphan_groups:
                    orphan_groups.sort(key=lambda x: x.get('chat_id', 0))
                    if num_accounts > 1:
                        try:
                            my_idx = session_phones.index(self.phone)
                            my_orphans = [g for i, g in enumerate(orphan_groups) if i % num_accounts == my_idx]
                            groups.extend(my_orphans)
                        except ValueError:
                            groups.extend(orphan_groups)
                    else:
                        groups.extend(orphan_groups)

                if other_groups_count > 0:
                    self.logger.info(f"🛡️ Skipping {other_groups_count} groups managed by other accounts.")

                if not groups:
                    await self.update_status("Sleeping (No assigned groups)")
                    try:
                        self.wake_up_event.clear()
                        await asyncio.wait_for(self.wake_up_event.wait(), timeout=60)
                    except asyncio.TimeoutError:
                        pass
                    continue

                messages = await self.get_all_saved_messages()
                if not messages:
                    await self.update_status("Sleeping (No ads)")
                    try:
                        self.wake_up_event.clear()
                        await asyncio.wait_for(self.wake_up_event.wait(), timeout=60)
                    except asyncio.TimeoutError:
                        pass
                    continue
                
                config = await self._get_cached_config()
                if not is_premium:
                    copy_mode = False
                    shuffle_mode = False
                    interval_minutes = 15
                    send_mode = "sequential"
                    group_gap = GROUP_GAP_SECONDS
                    msg_gap = MESSAGE_GAP_SECONDS
                else:
                    copy_mode = config.get("copy_mode", False)
                    shuffle_mode = config.get("shuffle_mode", False)
                    interval_minutes = config.get("interval_min", DEFAULT_INTERVAL_MINUTES)
                    send_mode = config.get("send_mode", "sequential")
                    group_gap = int(config.get("group_gap") or GROUP_GAP_SECONDS)
                    msg_gap = int(config.get("message_gap") or MESSAGE_GAP_SECONDS)
                
                effective_group_gap = max(group_gap, warmup_min_gap) if warmup_min_gap > 0 else group_gap
                self.adaptive_group_gap.base_gap = int(round(effective_group_gap * night_mult))
                self.adaptive_msg_gap.base_gap = int(round(msg_gap * night_mult))
                
                if shuffle_mode:
                    self.logger.info("🔀 Shuffle Mode: Randomized group order.")
                    random.shuffle(groups)

                # Re-prime dialogs only if initial priming failed
                if not self._dialogs_primed:
                    try:
                        async for dialog in self.client.iter_dialogs(limit=1000):
                            try:
                                d_peer_id = utils.get_peer_id(dialog.entity)
                                self._entity_cache[d_peer_id] = dialog.entity
                            except Exception:
                                pass
                            self._entity_cache[dialog.id] = dialog.entity
                        self._dialogs_primed = True
                    except Exception:
                        pass

                # 4. Build tasks based on Send Mode
                tasks = []
                
                if send_mode == "sequential":
                    for msg in messages:
                        for group in groups:
                            tasks.append((msg, group))
                elif send_mode in ("cycle", "loop", "single"):
                    current_ad_idx = config.get("current_ad_index", 0)
                    selected_msg = messages[current_ad_idx % len(messages)]
                    for group in groups:
                        tasks.append((selected_msg, group))
                elif send_mode == "rotate":
                    for i, group in enumerate(groups):
                        msg = messages[i % len(messages)]
                        tasks.append((msg, group))
                elif send_mode == "random":
                    for group in groups:
                        msg = random.choice(messages)
                        tasks.append((msg, group))
                elif send_mode == "smart":
                    for group in groups:
                        msg = self.select_smart_ad(group, messages)
                        if msg:
                            tasks.append((msg, group))
                
                self.logger.info(f"📋 {len(tasks)} tasks ({send_mode}) | {len(groups)} groups × {len(messages)} ads")

                success_groups = []
                failed_groups = []
                skipped_dedup = 0
                last_send_time = None
                last_msg_id = None
                last_chat_id = None

                # --- Animated Progress Tracker Setup ---
                total_tasks = len(tasks)
                success_count = 0
                failed_count = 0
                skipped_count = 0
                skip_reasons = {}
                health_success = 0
                health_failed = 0
                
                # Build initial report
                user_label = await self.get_user_label()
                initial_report = build_progress_bar_report(
                    user_label=user_label,
                    send_mode=send_mode,
                    index=0,
                    total=total_tasks,
                    success_count=0,
                    failed_count=0,
                    skipped_count=0,
                    current_chat_title=None,
                    completed=False
                )
                
                # Send to central log channel and get message ID
                progress_msg_central_id = await send_central_log_return_id(initial_report)
                
                import time
                last_progress_edit_time = time.time()
                
                async def update_progress_msg(index: int, current_chat_title: Optional[str] = None, completed: bool = False):
                    nonlocal last_progress_edit_time
                    now_time = time.time()
                    # Throttle edits to 15s to avoid Bot API 429 limits (always emit first/last/completed)
                    if not completed and index > 0 and index < total_tasks and now_time - last_progress_edit_time < 15.0:
                        return
                    
                    report_text = build_progress_bar_report(
                        user_label=user_label,
                        send_mode=send_mode,
                        index=index,
                        total=total_tasks,
                        success_count=success_count,
                        failed_count=failed_count,
                        skipped_count=skipped_count + skipped_dedup,
                        current_chat_title=current_chat_title,
                        completed=completed
                    )
                    
                    # Update central progress log
                    if progress_msg_central_id:
                        await edit_central_log(progress_msg_central_id, report_text)
                            
                    last_progress_edit_time = now_time

                from db.database import get_database as _get_cycle_db
                _cycle_db = _get_cycle_db()

                # 5. Process tasks with adaptive delays
                for i, (msg, group) in enumerate(tasks):
                    if not self.running: break
                    
                    if getattr(self, 'ads_updated', False):
                        self.logger.info("📢 Ad update detected mid-cycle! Aborting current task queue to send updated ads immediately.")
                        self.ads_updated = False
                        self.wake_up_event.clear()
                        break

                    # Dynamically adjust pacing for active hours / night mode mid-cycle
                    if i % 10 == 0 and i > 0:
                        night_now = await is_night_mode()
                        night_mult = _get_active_hours_multiplier(night_now)
                        self.adaptive_group_gap.base_gap = int(round(effective_group_gap * night_mult))
                        self.adaptive_msg_gap.base_gap = int(round(msg_gap * night_mult))
                    
                    # Fast-skip ads already proven deleted/broken earlier in this cycle
                    if msg.id in getattr(self, "_bad_ad_ids", ()):
                        skipped_count += 1
                        skip_reasons["bad_ad"] = skip_reasons.get("bad_ad", 0) + 1
                        continue

                    chat_id = group.get("chat_id")
                    chat_title = group.get('chat_title', 'Unknown')
                    
                    # V6: Lightweight real-time pause/remove check (scoped to this account_phone)
                    group_q = {"user_id": self.user_id, "chat_id": chat_id}
                    if group.get("account_phone"):
                        group_q["account_phone"] = group["account_phone"]
                    _curr_group = await _cycle_db.groups.find_one(group_q, {"enabled": 1})
                    if not _curr_group or not _curr_group.get("enabled", True):
                        self.logger.info(f"⏭️ Group {chat_title} paused/removed during cycle. Skipping.")
                        skipped_count += 1
                        skip_reasons["paused_or_removed"] = skip_reasons.get("paused_or_removed", 0) + 1
                        await update_progress_msg(i + 1)
                        continue

                    # V6: Cycle deduplication
                    dedup_key = (msg.id, chat_id)
                    if dedup_key in self._sent_this_cycle:
                        skipped_dedup += 1
                        await update_progress_msg(i + 1)
                        continue
                    
                    # Update progress bar to show we are currently sending to this group
                    await update_progress_msg(i, current_chat_title=chat_title)
                    
                    # Enforce timing gap before sending
                    if last_send_time is not None:
                        # Determine which gap to use:
                        # Use Msg Gap when switching message or when sending consecutive messages to the same group
                        is_same_group = (last_chat_id is not None and chat_id == last_chat_id)
                        is_different_msg = (last_msg_id is not None and msg.id != last_msg_id)
                        if is_same_group or (send_mode == "sequential" and is_different_msg):
                            target_gap = self.adaptive_msg_gap.get_gap()
                            gap_type = "Msg Gap"
                        else:
                            target_gap = self.adaptive_group_gap.get_gap()
                            gap_type = "Group Gap"
                        
                        elapsed = (datetime.utcnow() - last_send_time).total_seconds()
                        if elapsed < target_gap:
                            sleep_time = target_gap - elapsed
                            sleep_start = datetime.utcnow()
                            await self.update_status(f"{gap_type} ({int(sleep_time)}s)")
                            while (datetime.utcnow() - sleep_start).total_seconds() < sleep_time and self.running:
                                chunk = min(10.0, max(0.5, sleep_time - (datetime.utcnow() - sleep_start).total_seconds()))
                                try:
                                    self.wake_up_event.clear()
                                    await asyncio.wait_for(self.wake_up_event.wait(), timeout=chunk)
                                    if getattr(self, 'ads_updated', False):
                                        self.logger.info("📢 Ad update detected during delay! Aborting cycle immediately to send updated ads.")
                                        self.ads_updated = False
                                        self.wake_up_event.clear()
                                        break
                                except asyncio.TimeoutError:
                                    pass
                            
                            if getattr(self, 'ads_updated', False) or not self.running:
                                self.ads_updated = False
                                self.wake_up_event.clear()
                                break

                    self.logger.info(f"📤 [{i+1}/{len(tasks)}] → {chat_title}")
                    await self.update_status(f"Sending ({i+1}/{len(tasks)})")
                    
                    success, flood_triggered, flood_wait = await self.forward_single_message(msg, group, copy_mode=copy_mode)
                    
                    # Update timing indicators for next task
                    last_send_time = datetime.utcnow()
                    last_msg_id = msg.id
                    last_chat_id = chat_id
                    
                    if not self.running:
                        self.logger.info("Aborting cycle loop: session is stopping (possibly due to circuit breaker).")
                        break
                    
                    if success:
                        success_groups.append(chat_title)
                        self._sent_this_cycle.add(dedup_key)
                        success_count += 1
                        health_success += 1
                        self.message_counter += 1
                        
                        # Organic Stealth Rest Break: take a natural 30-50s pause every 30 sends
                        if self.message_counter > 0 and self.message_counter % 30 == 0:
                            rest_s = random.randint(30, 50)
                            self.logger.info(f"☕ Organic rest break ({rest_s}s) after {self.message_counter} total sends...")
                            await self.update_status(f"Coffee Break ({rest_s}s)")
                            await asyncio.sleep(rest_s)
                    else:
                        outcome = getattr(self, "_last_send_outcome", "error")
                        if outcome in ("group_removed", "skipped"):
                            # Cleaning dead/muted groups or skipping slowmode/bad ads is NOT an account failure
                            skipped_count += 1
                            skip_reasons[outcome] = skip_reasons.get(outcome, 0) + 1
                        else:
                            failed_groups.append(chat_title)
                            failed_count += 1
                            health_failed += 1
                    
                    # Check account health and take a break if weak mid-cycle
                    is_weak, reason = await self.check_account_health(health_success, health_failed)
                    if is_weak:
                        cooldown_minutes = 15
                        self.logger.warning(f"⚠️ Account health is weak ({reason}). Taking a {cooldown_minutes}-minute break...")
                        from worker.utils import send_central_log, build_error_log
                        user_label = await self.get_user_label()
                        asyncio.create_task(send_central_log(build_error_log(
                            user_label,
                            chat_title,
                            "⚠️ ACCOUNT HEALTH WEAK",
                            f"Account is weak due to: {reason}. Taking a {cooldown_minutes}-minute safety break mid-cycle."
                        )))
                        await self.update_status(f"Health Break ({cooldown_minutes}m)")
                        await asyncio.sleep(cooldown_minutes * 60)
                        self.error_streak = 0
                        health_success = 0
                        health_failed = 0
                        await self.update_status(f"Sending ({i+1}/{len(tasks)})")
                    
                    await update_progress_msg(i + 1)
                    
                    if flood_triggered:
                        self.adaptive_group_gap.multiplier = min(self.adaptive_group_gap.multiplier * 1.1, 5.0)
                        await self.update_status(f"FloodWait ({flood_wait}s)")
                        await asyncio.sleep(flood_wait)
                
                # Update progress bar to completed state
                await update_progress_msg(total_tasks, completed=True)
                
                # 6. Cycle complete — metrics and report
                # Enforce fixed 15 min interval for free users (slowed in Night Mode / shoulder hours)
                if not is_premium:
                    actual_interval = int(round(15 * night_mult))
                else:
                    actual_interval = int(round(max(interval_minutes, MIN_INTERVAL_MINUTES) * night_mult))
                cycle_duration = (datetime.utcnow() - self._cycle_start_time).total_seconds()
                self._last_cycle_duration = cycle_duration
                
                # Advance ad index for next cycle if in cycle/loop mode
                if send_mode in ("cycle", "loop", "single") and messages:
                    current_ad_idx = config.get("current_ad_index", 0)
                    next_ad_idx = (current_ad_idx + 1) % len(messages)
                    from models.user import update_user_config
                    asyncio.create_task(update_user_config(self.user_id, current_ad_index=next_ad_idx))
                    self.logger.info(f"🔄 Ad Cycle: Active ad rotated from index {current_ad_idx} to {next_ad_idx} for next cycle.")
                
                if success_groups or failed_groups:
                    sends_24h_success = 0
                    sends_24h_total = 0
                    try:
                        from db.database import get_database
                        db = get_database()
                        since_24h = datetime.utcnow() - timedelta(hours=24)
                        sends_24h_total = await db.send_logs.count_documents({
                            "user_id": self.user_id,
                            "sent_at": {"$gte": since_24h}
                        })
                        sends_24h_success = await db.send_logs.count_documents({
                            "user_id": self.user_id,
                            "sent_at": {"$gte": since_24h},
                            "status": "success"
                        })
                    except Exception as stats_err:
                        self.logger.error(f"Error fetching 24h stats for cycle report: {stats_err}")

                    from worker.utils import send_central_log, build_cycle_report
                    user_label = await self.get_user_label()
                    report = build_cycle_report(
                        user_label, success_groups, failed_groups,
                        send_mode, actual_interval,
                        cycle_duration=cycle_duration, skipped=skipped_dedup,
                        sends_24h_success=sends_24h_success,
                        sends_24h_total=sends_24h_total
                    )
                    asyncio.create_task(send_central_log(report))
                
                reason_str = f" {skip_reasons}" if skip_reasons else ""
                self.logger.info(
                    f"✅ Cycle done in {cycle_duration:.0f}s | "
                    f"✓{len(success_groups)} ✗{len(failed_groups)} skip={skipped_count}{reason_str} | "
                    f"Next in {actual_interval}m"
                )
                
                # Reset PeerFlood counter on successful cycle
                if len(success_groups) > 0:
                    self._peer_flood_count = 0
                    # Auto-recover groups paused due to account restrictions
                    try:
                        from models.group import resume_account_paused_groups
                        recovered = await resume_account_paused_groups(self.user_id)
                        if recovered > 0:
                            self.logger.info(f"🔄 Auto-recovered {recovered} groups paused by account restriction")
                    except Exception as e:
                        self.logger.warning(f"Group recovery check failed: {e}")
                
                # 7. Option 5 — Wait for next cycle with proportional human-like jitter (±15–18%)
                base_wait = actual_interval * 60
                wait_seconds = max(60, int(round(base_wait * random.uniform(0.85, 1.18))))
                elapsed = 0
                while elapsed < wait_seconds and self.running:
                    # Check if global branding check was requested by admin
                    global_settings = await get_cached_global_settings()
                    force_check_at = global_settings.get("force_branding_check_at")
                    if force_check_at:
                        if (not self.last_global_branding_check_at) or (force_check_at > self.last_global_branding_check_at):
                            self.logger.info("Global branding check requested by admin! Interrupted sleep.")
                            break

                    # If we were premium, check if our plan expired mid-sleep
                    if is_premium:
                        still_premium = await self._cached_is_plan_active()
                        if not still_premium:
                            self.logger.info("Plan expired mid-sleep. Interrupted sleep to enforce branding.")
                            break

                    rem_min = int((wait_seconds - elapsed) / 60)
                    await self.update_status(f"Next cycle in {rem_min}m")
                    sleep_chunk = min(60, wait_seconds - elapsed)
                    await asyncio.sleep(sleep_chunk)
                    elapsed += sleep_chunk

            except asyncio.CancelledError:
                break
            except Exception as e:
                self.error_streak += 1
                self.logger.error(f"Loop error (streak {self.error_streak}): {e}")
                await self.update_status("Error (Retrying)")
                backoff = min(60 * self.error_streak, 600)
                await asyncio.sleep(backoff)
    
    async def get_all_saved_messages(self) -> list:
        """
        Read-only fetch of user's Saved Messages (excluding commands, status replies, and empty/service messages).
        NEVER modifies, overwrites, inserts DEFAULT_AD_MESSAGE, or deletes anything in Saved Messages.
        """
        try:
            messages = []
            from shared.utils import is_system_or_command_message

            async for msg in self.client.iter_messages('me', limit=100):
                if is_system_or_command_message(msg):
                    continue
                if msg.id in getattr(self, "_bad_ad_ids", ()):
                    continue
                if not ((msg.text or "").strip() or getattr(msg, "media", None)):
                    continue
                messages.append(msg)

            messages.reverse()
            self._active_ad_ids = {m.id for m in messages if getattr(m, "id", None) is not None}
            return messages
        except Exception as e:
            logger.error(f"[User {self.user_id}] Error fetching saved messages: {e}")
            return []

    
    async def _resolve_entity(self, chat_id: int, chat_title: str, message_id: int) -> Optional[Any]:
        """
        Resolves a chat_id into a Telethon entity with smart caching.
        Saves failures to self._failed_entities to avoid redundant iter_dialogs calls.
        Returns the entity if found/valid, or None (logging and marking group failure in DB).
        """
        # 1. Check positive cache (raw ID & -100 supergroup prefix)
        if chat_id in self._entity_cache:
            return self._entity_cache[chat_id]
        if isinstance(chat_id, int) and chat_id > 0:
            prefixed = int(f"-100{chat_id}")
            if prefixed in self._entity_cache:
                self._entity_cache[chat_id] = self._entity_cache[prefixed]
                return self._entity_cache[prefixed]
            
        # 2. Check negative cache (cooldown: 1 hour)
        now = datetime.utcnow()
        if chat_id in self._failed_entities:
            fail_time, fail_reason = self._failed_entities[chat_id]
            if now - fail_time < timedelta(hours=1):
                self.logger.debug(f"Entity resolution for {chat_title} ({chat_id}) skipped due to cached failure: {fail_reason}")
                return None
        
        # 3. Resolve entity
        try:
            entity = None
            try:
                entity = await self.client.get_entity(chat_id)
            except (ValueError, TypeError):
                # If chat_id is positive integer or missing -100 prefix, try converting to supergroup ID (-100...)
                if isinstance(chat_id, int) and chat_id > 0:
                    try:
                        channel_id = int(f"-100{chat_id}")
                        entity = await self.client.get_entity(channel_id)
                    except Exception:
                        pass
                
                if not entity:
                    from telethon.tl.types import PeerChannel
                    if isinstance(chat_id, int) and chat_id > 0:
                        try:
                            entity = await self.client.get_entity(PeerChannel(chat_id))
                        except Exception:
                            pass
                
                if not entity:
                    raise ValueError(f"Could not resolve entity for {chat_id}")

            self._entity_cache[chat_id] = entity
            return entity
        except (ChannelInvalidError, UsernameNotOccupiedError, UsernameInvalidError, InviteHashExpiredError) as e:
            err_name = type(e).__name__
            self.logger.warning(f"❌ Pre-check failed: {chat_title} is invalid ({err_name}). Removing.")
            self._failed_entities[chat_id] = (now, f"Invalid group: {err_name}")
            asyncio.create_task(remove_group(self.user_id, chat_id))
            asyncio.create_task(self.log_send(chat_id, message_id, "removed", f"Pre-check: {err_name}"))
            return None
        except (ChatWriteForbiddenError, ChannelPrivateError, ChatAdminRequiredError, UserBannedInChannelError) as e:
            err_name = type(e).__name__
            self.logger.warning(f"❌ Pre-check: {chat_title} restricted ({err_name}). Removing.")
            self._failed_entities[chat_id] = (now, f"Restricted: {err_name}")
            asyncio.create_task(remove_group(self.user_id, chat_id))
            asyncio.create_task(self.log_send(chat_id, message_id, "removed", f"Pre-check: {err_name}"))
            return None
        except ValueError:
            # Private group not in cache — scan dialogs (limit=1000) and cache ALL dialogs in one pass
            self.logger.info(f"Entity not cached for {chat_id}, scanning dialogs...")
            try:
                entity = None
                async for dialog in self.client.iter_dialogs(limit=1000):
                    try:
                        d_peer_id = utils.get_peer_id(dialog.entity) if hasattr(utils, 'get_peer_id') else dialog.id
                        self._entity_cache[d_peer_id] = dialog.entity
                    except Exception:
                        d_peer_id = dialog.id
                    self._entity_cache[dialog.id] = dialog.entity
                    if (entity is None and (
                        dialog.id == chat_id or 
                        d_peer_id == chat_id or 
                        str(dialog.id) == str(chat_id) or 
                        (isinstance(chat_id, int) and str(dialog.id) == f"-100{chat_id}") or
                        str(dialog.id).endswith(str(abs(chat_id)))
                    )):
                        entity = dialog.entity
                if entity:
                    self._entity_cache[chat_id] = entity
                    return entity
                else:
                    raise ValueError("Not found in dialogs either")
            except Exception as dial_e:
                self.logger.warning(f"🗑 Entity not found for {chat_title} ({chat_id}): {dial_e}. Auto-removing.")
                self._failed_entities[chat_id] = (now, f"Value/Dialog error: {dial_e}")
                asyncio.create_task(remove_group(self.user_id, chat_id))
                asyncio.create_task(self.log_send(chat_id, message_id, "removed", f"Entity not found: {dial_e}"))
                return None
        except Exception as e:
            self.logger.warning(f"Could not resolve entity for {chat_id}: {e}")
            self._failed_entities[chat_id] = (now, f"Unexpected error: {e}")
            asyncio.create_task(self.log_send(chat_id, message_id, "failed", f"Entity error: {e}"))
            return None

    async def _activate_circuit_breaker(self, cooldown_until: datetime, reason: str):
        """
        Updates session in database with cooldown_until and stops the sender loop.
        Disconnects the client cleanly.
        """
        try:
            from db.database import get_database
            db = get_database()
            await db.sessions.update_one(
                {"user_id": self.user_id, "phone": self.phone},
                {"$set": {
                    "cooldown_until": cooldown_until,
                    "worker_status": f"Cooldown ({reason})",
                    "status_updated_at": datetime.utcnow()
                }}
            )
            self.logger.info(f"🔌 Circuit breaker activated. Session cooling down until {cooldown_until} UTC. Stopping loop.")
            self.running = False
            if self.client:
                await self.client.disconnect()
        except Exception as e:
            self.logger.error(f"Error activating circuit breaker: {e}")

    async def get_user_label(self) -> str:
        """
        Get a label for the user in logs:
        - Paid Upgraded Premium users: Full Name (@user_username) [💎 PREMIUM] (ID: user_id)
        - Free users & .free grants: Full Name (@user_username) ϟ Via @bot_username (ID: user_id)
        Ensures user's real Telegram @username is shown and distinct from bot username.
        """
        if (not getattr(self, "_profile_fetched", False)) and self.client:
            try:
                me = await self.client.get_me()
                if me:
                    self.first_name = me.first_name or ""
                    self.last_name = me.last_name or ""
                    self.username = me.username or ""
                    self._profile_fetched = True
            except Exception as e:
                self.logger.warning(f"Error fetching profile details: {e}")
        
        # Fallback: Check DB if username is missing
        if not getattr(self, "username", ""):
            try:
                from db.database import get_database
                db = get_database()
                user_doc = await db.users.find_one({"user_id": self.user_id})
                if user_doc:
                    if not getattr(self, "first_name", ""):
                        self.first_name = user_doc.get("first_name", "")
                    if not getattr(self, "last_name", ""):
                        self.last_name = user_doc.get("last_name", "")
                    self.username = user_doc.get("username", "")
            except Exception:
                pass

        first_name = getattr(self, "first_name", "")
        last_name = getattr(self, "last_name", "")
        
        # Clean any promo suffix if present in last_name for display
        clean_first = re.sub(r'(?:◕|ϟ|⚡|\bVɪᴀ\b|\bVia\b|\bBʏ\b|\bBY\b|\bBy\b)\s*@[A-Za-z0-9_]+', '', first_name, flags=re.IGNORECASE).strip()
        clean_last = re.sub(r'(?:◕|ϟ|⚡|\bVɪᴀ\b|\bVia\b|\bBʏ\b|\bBY\b|\bBy\b)\s*@[A-Za-z0-9_]+', '', last_name, flags=re.IGNORECASE).strip()
        for old_suffix in [
            "Bʏ @PhiloBots", "Bʏ @SpinifyAdsBot", "Bʏ @SpinifyAd", "Bʏ @automessageschedulerBot",
            "BY @PhiloBots", "BY @SpinifyAdsBot", "BY @SpinifyAd", "BY @automessageschedulerBot",
            "By @PhiloBots", "By @SpinifyAdsBot", "By @SpinifyAd", "By @automessageschedulerBot",
            "◕ @PhiloBots", "◕ @SpinifyAdsBot", "◕ @automessageschedulerBot",
            "ϟ @PhiloBots", "ϟ @SpinifyAdsBot", "ϟ @automessageschedulerBot",
            "ϟ Vɪᴀ @SpinifyAdsBot", "ϟ Vɪᴀ @PhiloBots", "ϟ Vɪᴀ @automessageschedulerBot",
            "Vɪᴀ @SpinifyAdsBot", "Vɪᴀ @PhiloBots", "Vɪᴀ @automessageschedulerBot",
            "Via @SpinifyAdsBot", "Via @PhiloBots", "Via @automessageschedulerBot",
        ]:
            clean_first = clean_first.replace(old_suffix, "").strip()
            clean_last = clean_last.replace(old_suffix, "").strip()

        full_name = f"{clean_first} {clean_last}".strip() or "User"
        user_uname = getattr(self, "username", "").lstrip("@")
        user_tag = f"(@{user_uname})" if user_uname else ""

        is_paid_upgrade = False
        try:
            from models.plan import get_plan
            user_plan = await get_plan(self.user_id)
            plan_type = (user_plan.get("plan_type") or "").lower() if user_plan else ""
            is_paid_upgrade = (
                self.user_id == OWNER_ID or
                (await self._cached_is_plan_active() and plan_type and not any(k in plan_type for k in ("free", "trial")))
            )
        except Exception:
            pass
        
        if is_paid_upgrade:
            if user_tag:
                return f"{full_name} {user_tag} [💎 PREMIUM] (ID: {self.user_id})"
            return f"{full_name} [💎 PREMIUM] (ID: {self.user_id})"
        else:
            bot_uname = (MAIN_BOT_USERNAME or "SpinifyAdsBot").lstrip("@")
            if not bot_uname or bot_uname.lower() in ["automessageschedulerbot", "philobots"]:
                bot_uname = "SpinifyAdsBot"
            if user_tag:
                return f"{full_name} {user_tag} Bʏ @SpinifyAd (ID: {self.user_id})"
            return f"{full_name} Bʏ @SpinifyAd (ID: {self.user_id})"

    async def log_send(self, chat_id: int, saved_msg_id: int, status: str = "success", error: Optional[str] = None):
        """Log sending attempt to DB. Central log channel receives clean cycle/progress cards only."""
        await db_log_send(self.user_id, chat_id, saved_msg_id, status, error, phone=self.phone)
        return


    async def forward_single_message(self, message, group: dict, copy_mode: bool = False) -> tuple:
        """
        Forward or copy a single message to a single group.
        Returns: (success: bool, flood_triggered: bool, flood_wait_seconds: int)
        """
        chat_id = group.get("chat_id")
        chat_title = group.get("chat_title", "Unknown")
        self._last_send_outcome = "error"
        
        try:
            # ── STEP 1: Pre-validate entity (PREVENTS most errors) ──────────
            entity = await self._resolve_entity(chat_id, chat_title, message.id)
            if not entity:
                self._last_send_outcome = "group_removed"
                return (False, False, 0)
            
            # ── V6 Stealth: Read History Simulation ──────────────────────
            # Mimics an organic human user opening and viewing the group before sending
            try:
                from telethon.tl.functions.messages import ReadHistoryRequest
                await self.client(ReadHistoryRequest(peer=entity, max_id=0))
            except Exception:
                pass

            # ── V6: Dynamic organic pre-send action (1.2-2.5s) ─
            from telethon.tl.types import MessageMediaWebPage
            media_file = None if isinstance(message.media, MessageMediaWebPage) else message.media

            action_type = 'typing'
            if media_file:
                media_class = type(media_file).__name__
                if "Photo" in media_class:
                    action_type = 'photo'
                elif "Document" in media_class:
                    doc = getattr(media_file, 'document', None)
                    mime = getattr(doc, 'mime_type', '') if doc else ''
                    if 'video' in mime:
                        action_type = 'video'
                    elif 'audio' in mime or 'ogg' in mime:
                        action_type = 'audio'
                    else:
                        action_type = 'document'
                else:
                    action_type = 'document'
            
            try:
                async with self.client.action(entity, action_type):
                    await asyncio.sleep(random.uniform(1.2, 2.5))
            except Exception:
                pass

            # ── STEP 6: Topic Awareness ──────────────────────────────────────
            topic_id = group.get("topic_id")

            # ── STEP 7: Send the message ─────────────────────────────────────
            # Safeguard: skip empty messages or system/status messages
            from shared.utils import is_system_or_command_message
            if is_system_or_command_message(message):
                self.logger.warning(f"Safeguard triggered: prevented system/status message {getattr(message, 'id', '')} from being forwarded to {chat_title}")
                self._last_send_outcome = "skipped"
                return (False, False, 0)

            if not message.text and not message.media:
                self.logger.warning("Skipping empty message")
                self._last_send_outcome = "skipped"
                return (False, False, 0)

            # Get daily sequence number for ad (small-caps formatting preserved)
            seq_num = await get_next_ad_sequence_number(self.user_id, self.phone)
            from shared.utils import to_small_caps
            orig_text = to_small_caps(message.text or "")
            ad_text = (orig_text + f"\n\nID = #{seq_num}") if orig_text else f"ID = #{seq_num}"

            # Only reuse original formatting_entities if UTF-16 length matches after transformation
            safe_entities = None
            if orig_text and message.entities:
                try:
                    raw_u16 = len((message.text or "").encode("utf-16-le")) // 2
                    new_u16 = len(orig_text.encode("utf-16-le")) // 2
                    if raw_u16 == new_u16:
                        safe_entities = message.entities
                except Exception:
                    safe_entities = None

            # Try forwarding directly from Saved Messages when copy_mode=False;
            # fall back cleanly to copy send_message if forwarding is restricted or topic_id is set.
            forwarded_ok = False
            if not copy_mode and not topic_id:
                try:
                    await self.client.forward_messages(
                        entity=entity,
                        messages=message.id,
                        from_peer='me',
                    )
                    forwarded_ok = True
                except RPCError as fwd_err:
                    fwd_str = str(fwd_err).upper()
                    if any(k in fwd_str for k in ("CHAT_FORWARDS_RESTRICTED", "FORWARDS_RESTRICTED", "MESSAGE_ID_INVALID", "OPERATION ON SUCH MESSAGE")):
                        self.logger.info(f"Forward fallback to copy send in {chat_title}: {fwd_str[:60]}")
                    else:
                        raise fwd_err

            if not forwarded_ok:
                # Copy send path (small-caps + ID = #seq, topic support & safe entity/media fallbacks)
                try:
                    await self.client.send_message(
                        entity=entity,
                        message=ad_text,
                        file=media_file,
                        formatting_entities=safe_entities,
                        reply_to=topic_id
                    )
                except RPCError as send_err:
                    err_str = str(send_err).upper()
                    # 0. Formatting entity mismatch fallback — retry as plain text/media instead of failing
                    if safe_entities and ("ENTITY" in err_str or "UTF" in err_str):
                        self.logger.warning(f"Entity offset mismatch in {chat_title}, retrying without formatting_entities...")
                        await self.client.send_message(
                            entity=entity,
                            message=ad_text,
                            file=media_file,
                            formatting_entities=None,
                            reply_to=topic_id
                        )
                    # 1. Topic closed or invalid reply_to fallback
                    elif topic_id and ("TOPIC_CLOSED" in err_str or "REPLY_MESSAGE_ID_INVALID" in err_str or "TOPIC_DELETED" in err_str):
                        self.logger.warning(f"Topic {topic_id} closed/invalid in {chat_title}, trying fallback to main chat...")
                        await self.client.send_message(
                            entity=entity,
                            message=ad_text,
                            file=media_file,
                            formatting_entities=safe_entities
                        )
                    # 2. Expired media / file reference invalid retry
                    elif media_file and ("MESSAGE_ID_INVALID" in err_str or "FILE_REFERENCE_EXPIRED" in err_str or "OPERATION ON SUCH MESSAGE" in err_str):
                        self.logger.info(f"Media reference expired, re-fetching Saved Message {message.id}...")
                        fresh_msg = await self.client.get_messages("me", ids=message.id)
                        fresh_file = None if (fresh_msg and fresh_msg.media and isinstance(fresh_msg.media, MessageMediaWebPage)) else getattr(fresh_msg, 'media', None)
                        if fresh_msg and fresh_file:
                            await self.client.send_message(
                                entity=entity,
                                message=ad_text,
                                file=fresh_file,
                                formatting_entities=safe_entities,
                                reply_to=topic_id
                            )
                        else:
                            raise send_err
                    else:
                        raise send_err

            mode_tag = "Forwarded" if forwarded_ok else "Sent"
            log_action = f"{mode_tag} [ID = #{seq_num}]" + (f" (Topic {topic_id})" if topic_id else "")
            
            self.logger.info(f"{log_action} message {message.id} to {chat_title}")
            self.adaptive_group_gap.on_success()
            self.adaptive_msg_gap.on_success()
            self.error_streak = 0
            
            # Log in background to not block the main sender loop
            asyncio.create_task(self.log_send(
                chat_id=chat_id,
                saved_msg_id=message.id,
                status="success"
            ))
            
            # Clear failing status on success
            self._last_send_outcome = "sent"
            asyncio.create_task(clear_group_fail(self.user_id, chat_id))
            return (True, False, 0)
            
        except Exception as e:
            # Map the error to clean output
            mapped = map_telegram_error(e)
            err_code = mapped["error_code"]
            disp_msg = mapped["display_message"]
            severity = mapped["severity"]
            
            # Special core logic handlers for certain errors
            if err_code == "FLOOD_WAIT":
                seconds = getattr(e, 'seconds', 30)
                self.logger.warning(f"FloodWait: {seconds}s on {chat_title}")
                self.adaptive_group_gap.on_flood(seconds)
                self.adaptive_msg_gap.on_flood(seconds)
                asyncio.create_task(self.log_send(chat_id, message.id, "flood_wait", disp_msg))
                
                # Circuit breaker check: if flood wait is over 5 minutes (300 seconds)
                if seconds > 300:
                    self.logger.error(f"🚨 Long FloodWait ({seconds}s) on {chat_title} — activating circuit breaker.")
                    self.running = False
                    cooldown_until = datetime.utcnow() + timedelta(seconds=int(seconds * 1.1) + 5)
                    asyncio.create_task(self._activate_circuit_breaker(cooldown_until, f"FloodWait ({seconds}s)"))
                    # Auto-appeal to SpamBot for long flood waits
                    from shared.spambot_appeal import appeal_to_spambot
                    asyncio.create_task(appeal_to_spambot(self.client, self.phone, self.user_id, f"Long FloodWait ({seconds}s)"))
                
                return (False, True, int(seconds * 1.1) + 5)
                
            elif err_code == "PEER_FLOOD":
                self.running = False
                self.error_streak += 1
                self._peer_flood_count += 1
                cooldown_hours = min(2 ** (self._peer_flood_count - 1), 8)
                cooldown_secs = cooldown_hours * 3600
                self.logger.error(f"🚨 PeerFlood on {chat_title} — cooldown {cooldown_hours}h (flood #{self._peer_flood_count})")
                asyncio.create_task(self.log_send(chat_id, message.id, "peer_flood", disp_msg))
                
                from worker.utils import send_central_log, build_error_log
                user_label = await self.get_user_label()
                asyncio.create_task(send_central_log(build_error_log(
                    user_label, chat_title, "🚨 PEER FLOOD", f"Account restricted — {cooldown_hours}h cooldown"
                ), dedupe_key=f"pf:{self.user_id}:{self.phone}", cooldown_seconds=1800))
                
                # Auto-appeal to SpamBot to request limit removal
                from shared.spambot_appeal import appeal_to_spambot
                asyncio.create_task(appeal_to_spambot(self.client, self.phone, self.user_id, f"PeerFlood (flood #{self._peer_flood_count})"))
                
                # Activate circuit breaker for PeerFlood
                cooldown_until = datetime.utcnow() + timedelta(seconds=cooldown_secs)
                asyncio.create_task(self._activate_circuit_breaker(cooldown_until, f"PeerFlood ({cooldown_hours}h)"))
                
                return (False, True, cooldown_secs)
                
            elif err_code == "ACCOUNT_DEACTIVATED":
                self.logger.error(f"🛑 Account {self.phone} is deactivated by Telegram!")
                asyncio.create_task(mark_session_disabled(self.user_id, self.phone, reason="User Deactivated"))
                asyncio.create_task(self.log_send(chat_id, message.id, "failed", disp_msg))
                from worker.utils import send_central_log, build_error_log
                user_label = await self.get_user_label()
                asyncio.create_task(send_central_log(build_error_log(user_label, chat_title, "🛑 ACCOUNT DEACTIVATED", "Session permanently disabled")))
                self.running = False
                return (False, False, 0)
                
            elif err_code in (
                "FORBIDDEN",
                "TOPIC_CLOSED",
                "DISCUSSION_GROUP_REQUIRED",
                "LINK_INVALID",
                "PERMISSION_DENIED",
                "ENTITY_NOT_FOUND",
                "NOT_JOINED",
                "PAID_MESSAGE_REQUIRED",
            ):
                self.logger.warning(f"🗑 Auto-removing group {chat_title}: {disp_msg} ({err_code})")
                self._last_send_outcome = "group_removed"
                asyncio.create_task(remove_group(self.user_id, chat_id))
                asyncio.create_task(self.log_send(chat_id, message.id, "removed", f"{err_code}: {disp_msg}"))
                return (False, False, 0)

            elif err_code in ["MESSAGE_DELETED", "EMPTY_MESSAGE"]:
                self.logger.warning(f"🧹 Skipping broken/empty ad #{message.id} ({err_code})")
                self._last_send_outcome = "skipped"
                if not hasattr(self, "_bad_ad_ids"):
                    self._bad_ad_ids = set()
                self._bad_ad_ids.add(message.id)
                asyncio.create_task(self.log_send(chat_id, message.id, "skipped", disp_msg))
                return (False, False, 0)

            elif err_code == "SLOWMODE":
                seconds = getattr(e, 'seconds', 0)
                if seconds and seconds <= 60:
                    self.logger.warning(f"⏳ Slowmode wait ({seconds}s) on {chat_title} — waiting short cooldown...")
                    await asyncio.sleep(seconds + 1)
                    try:
                        await self.client.send_message(
                            entity=entity,
                            message=ad_text,
                            file=media_file,
                            formatting_entities=message.entities if orig_text else None,
                            reply_to=topic_id
                        )
                        self.adaptive_group_gap.on_success()
                        self.adaptive_msg_gap.on_success()
                        self.error_streak = 0
                        self._last_send_outcome = "sent"
                        asyncio.create_task(self.log_send(chat_id=chat_id, saved_msg_id=message.id, status="success"))
                        asyncio.create_task(clear_group_fail(self.user_id, chat_id))
                        return (True, False, 0)
                    except Exception:
                        pass
                self.logger.warning(f"⏳ Slow mode in {chat_title} — skipping without penalty")
                self._last_send_outcome = "skipped"
                asyncio.create_task(self.log_send(chat_id, message.id, "skipped", disp_msg))
                return (False, False, 0)

            elif getattr(e, 'message', '') == "FROZEN_PARTICIPANT_MISSING":
                self.logger.error(f"🛑 Account {self.phone} is FROZEN by Telegram!")
                asyncio.create_task(mark_group_failing(self.user_id, chat_id, "Account Frozen"))
                return (False, False, 0)

            elif isinstance(e, RPCError):
                self.logger.warning(f"⚠️ RPC error in {chat_title}: {disp_msg} ({err_code}). Marking failing.")
                asyncio.create_task(mark_group_failing(self.user_id, chat_id, disp_msg))
                asyncio.create_task(self.log_send(chat_id, message.id, "failed", disp_msg))
                return (False, False, 0)

            else:
                self.error_streak += 1
                self.logger.error(f"Error forwarding to {chat_title}: {disp_msg} ({type(e).__name__})")
                asyncio.create_task(self.log_send(chat_id, message.id, "failed", disp_msg))
                return (False, False, 0)

    async def _connection_watchdog(self):
        """Background heartbeat with smart authorization check."""
        while self.running:
            try:
                await asyncio.sleep(600) # Every 10 minutes
                if self.client and self.client.is_connected():
                    # 1. Network Ping
                    await self.client.get_me()
                    
                    # 2. Authorization Check (Prevents ghost runs)
                    if not await self.client.is_user_authorized():
                        self.logger.error("Session revoked or unauthorized. Stopping sender.")
                        self.running = False
                        await self.update_status("🔴 Session Revoked")
                        return

                    self.last_heartbeat = datetime.utcnow()
                elif self.running:
                    self.logger.warning("Watchdog detected disconnected client. Reconnecting...")
                    await self.client.connect()
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Watchdog heartbeat error: {e}")

    async def _branding_enforcement_loop(self):
        """Background task that runs branding enforcement check every 15 minutes to prevent API rate limits."""
        self.logger.info("Branding enforcement background loop started.")
        while self.running:
            try:
                await self._enforce_profile_branding()
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Error in branding background loop: {e}")
            await asyncio.sleep(900)  # 15 minutes safe interval
