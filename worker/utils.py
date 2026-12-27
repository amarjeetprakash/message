"""
Utility functions for the Worker service.
"""

from datetime import datetime
from typing import Optional
import pytz

from config import TIMEZONE, NIGHT_MODE_START_HOUR, NIGHT_MODE_END_HOUR

IST = pytz.timezone(TIMEZONE)

_night_mode_cache = {"value": False, "expires_at": 0.0}
_log_bot_cache: dict = {}


async def _get_log_bot(token: str):
    """Reuse one initialized Bot/HTTPX client per event loop instead of reconnecting on every log call."""
    import asyncio
    from shared.bot_init import create_base_bot
    loop = asyncio.get_running_loop()
    key = (id(loop), token)
    bot = _log_bot_cache.get(key)
    if bot is None:
        bot = create_base_bot(token=token)
        await bot.initialize()
        _log_bot_cache[key] = bot
    return bot


async def is_night_mode() -> bool:
    """
    Check if current time is within night mode hours (cached 60s).
    Night mode: 00:00 - 06:00 IST
    Overrides based on global settings:
    - force=on: always true
    - force=off: always false
    - force=auto: time-based
    """
    import time as _t
    now_mono = _t.monotonic()
    if now_mono < _night_mode_cache["expires_at"]:
        return _night_mode_cache["value"]

    from db.models import get_global_settings
    settings = await get_global_settings()
    force = settings.get("night_mode_force", "auto")
    
    if force == "on":
        result = True
    elif force == "off":
        result = False
    else:
        now_ist = datetime.now(IST)
        current_hour = now_ist.hour
        result = NIGHT_MODE_START_HOUR <= current_hour < NIGHT_MODE_END_HOUR

    _night_mode_cache["value"] = result
    _night_mode_cache["expires_at"] = now_mono + 60.0
    return result


def seconds_until_morning() -> int:
    """
    Calculate seconds until night mode ends (06:00 IST).
    """
    now_ist = datetime.now(IST)
    
    # Target is 06:00 today or tomorrow
    morning = now_ist.replace(
        hour=NIGHT_MODE_END_HOUR,
        minute=0,
        second=0,
        microsecond=0
    )
    
    if now_ist >= morning:
        # Already past 6 AM, this shouldn't happen during night mode
        # but calculate for tomorrow just in case
        from datetime import timedelta
        morning += timedelta(days=1)
    
    delta = morning - now_ist
    return int(delta.total_seconds())


def format_time_remaining(seconds: int) -> str:
    """Format seconds into human-readable string."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


import logging

class UserLogAdapter(logging.LoggerAdapter):
    """
    Adapter that adds user context to log messages.
    Usage:
        logger = UserLogAdapter(original_logger, {'user_id': 123, 'phone': '+1234'})
        logger.info("Message") -> "[User 123][+1234] Message"
    """
    def process(self, msg, kwargs):
        user_id = self.extra.get('user_id', 'Unknown')
        phone = self.extra.get('phone', 'Unknown')
        return f"[User {user_id}][{phone}] {msg}", kwargs


# ═══════════════════════════════════════════════════════
#  CENTRAL LOG CHANNEL — Modern Executive HTML Cards
# ═══════════════════════════════════════════════════════

import html as _html
import time as _time

_log_dedupe: dict[str, float] = {}


def _esc(val) -> str:
    return _html.escape(str(val if val is not None else ""), quote=True)


def _bar(pct: int, width: int = 10) -> str:
    filled = max(0, min(width, int(round((pct / 100.0) * width))))
    return "█" * filled + "░" * (width - filled)


def _should_emit_log(dedupe_key: Optional[str], cooldown_seconds: float) -> bool:
    if not dedupe_key or cooldown_seconds <= 0:
        return True
    now = _time.monotonic()
    if now - _log_dedupe.get(dedupe_key, 0.0) < cooldown_seconds:
        return False
    _log_dedupe[dedupe_key] = now
    if len(_log_dedupe) > 3000:
        cutoff = now - 3600.0
        for k in [k for k, v in _log_dedupe.items() if v < cutoff][:1500]:
            _log_dedupe.pop(k, None)
    return True


async def send_central_log(text: str, dedupe_key: Optional[str] = None, cooldown_seconds: float = 0.0):
    """Send an update log to the central LOG_CHANNEL_ID using MAIN_BOT_TOKEN (with optional throttling)."""
    from config import LOG_CHANNEL_ID
    if not LOG_CHANNEL_ID:
        logging.getLogger(__name__).debug("LOG_CHANNEL_ID is not set — skipping central log")
        return
    if not _should_emit_log(dedupe_key, cooldown_seconds):
        return
    try:
        from config import MAIN_BOT_TOKEN
        if not MAIN_BOT_TOKEN:
            logging.getLogger(__name__).warning("MAIN_BOT_TOKEN is empty — cannot send to log channel")
            return
        from shared.bot_init import create_base_bot

        if len(text) > 4096:
            text = text[:4090] + "\n..."

        bot = await _get_log_bot(MAIN_BOT_TOKEN)
        await bot.send_message(
            chat_id=LOG_CHANNEL_ID,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
    except Exception as e:
        _logger = logging.getLogger(__name__)
        error_str = str(e)
        _logger.error(f"Failed to send central log to {LOG_CHANNEL_ID}: {error_str}")
        if "parse" in error_str.lower() or "can't" in error_str.lower():
            try:
                from config import MAIN_BOT_TOKEN
                bot = await _get_log_bot(MAIN_BOT_TOKEN)
                await bot.send_message(chat_id=LOG_CHANNEL_ID, text=text)
            except Exception as retry_e:
                _logger.error(f"Retry without parse_mode also failed: {retry_e}")


async def send_direct_user_message(user_id: int, text: str):
    """Send a private message to a user directly from the Main Bot using MAIN_BOT_TOKEN."""
    from config import MAIN_BOT_TOKEN
    if not MAIN_BOT_TOKEN:
        logging.getLogger(__name__).warning("MAIN_BOT_TOKEN is empty — cannot send direct message")
        return
    bot = await _get_log_bot(MAIN_BOT_TOKEN)
    await bot.send_message(chat_id=user_id, text=text, parse_mode="HTML")


def mask_phone(phone: str) -> str:
    """Mask a phone number for privacy: +91****82"""
    if not phone or len(phone) < 6:
        return "****"
    return f"{phone[:3]}****{phone[-2:]}"


def build_live_update(user_label: str, chat_title: str, action: str, index: int, total: int) -> str:
    """Modern HTML live-update card for a single successful send."""
    time_str = datetime.now(IST).strftime("%I:%M %p IST")
    pct = int((index / total) * 100) if total > 0 else 0
    return (
        f"🟢 <b>LIVE DELIVERY</b>  ·  <code>{index}/{total}</code>\n"
        f"<blockquote>"
        f"<b>User</b>      <code>{_esc(user_label)}</code>\n"
        f"<b>Target</b>    <code>{_esc(chat_title[:45])}</code>\n"
        f"<b>Action</b>    {_esc(action)}\n"
        f"<b>Progress</b>  <code>{_bar(pct)}</code> <b>{pct}%</b>"
        f"</blockquote>\n"
        f"<i>{time_str}</i>"
    )


def build_cycle_report(
    user_label: str,
    success_groups: list,
    failed_groups: list,
    send_mode: str,
    interval: int,
    cycle_duration: float = 0,
    skipped: int = 0,
    sends_24h_success: int = None,
    sends_24h_total: int = None,
) -> str:
    """Clean modern HTML cycle summary report (only clean delivered highlights)."""
    time_str = datetime.now(IST).strftime("%d %b %Y · %I:%M %p IST")
    ok_count = len(success_groups)
    fail_count = len(failed_groups)
    total = ok_count + fail_count
    rate = int((ok_count / total) * 100) if total > 0 else 0

    if cycle_duration > 0:
        dur_min, dur_sec = divmod(int(cycle_duration), 60)
        dur_str = f"{dur_min}m {dur_sec}s" if dur_min > 0 else f"{dur_sec}s"
        throughput = f"{(ok_count / (cycle_duration / 60)):.1f}/min"
    else:
        dur_str = "—"
        throughput = "—"

    badge = "🟢 HEALTHY" if rate >= 85 else ("🟡 MIXED" if rate >= 50 else "🔴 ATTENTION")

    rows = [
        f"<b>User</b>        <code>{_esc(user_label)}</code>",
        f"<b>Mode</b>        <code>{_esc(send_mode.upper())}</code> · every <code>{interval}m</code>",
        f"<b>Delivered</b>   <code>{ok_count}</code>  |  <b>Cleaned</b> <code>{fail_count}</code>"
        + (f"  |  <b>Skipped</b> <code>{skipped}</code>" if skipped > 0 else ""),
        f"<b>Success</b>     <code>{_bar(rate)}</code> <b>{rate}%</b>",
        f"<b>Speed</b>       <code>{dur_str}</code> · <code>{throughput}</code>",
    ]
    if sends_24h_success is not None and sends_24h_total is not None:
        rows.append(f"<b>24h Total</b>   <code>{sends_24h_success}/{sends_24h_total}</code> delivered")

    text = (
        f"📊 <b>CYCLE REPORT</b>  ·  <code>{badge}</code>\n"
        f"<blockquote>" + "\n".join(rows) + "</blockquote>"
    )

    if success_groups:
        unique_ok = list(dict.fromkeys(success_groups))
        preview = "\n".join(f"• {_esc(g[:42])}" for g in unique_ok[:10])
        more = f"\n<i>+{len(unique_ok) - 10} more delivered</i>" if len(unique_ok) > 10 else ""
        text += f"\n\n<b>✅ Delivered ({len(unique_ok)})</b>\n{preview}{more}"

    if fail_count > 0:
        text += f"\n\n<i>🧹 {fail_count} failing target(s) paused or auto-removed to keep list clean.</i>"

    text += f"\n\n<i>Spinify Ads · {time_str}</i>"
    return text


def build_error_log(user_label: str, chat_title: str, error_type: str, detail: str = "") -> str:
    """Clean modern HTML alert card for critical errors."""
    time_str = datetime.now(IST).strftime("%d %b · %I:%M %p IST")
    rows = [
        f"<b>User</b>    <code>{_esc(user_label)}</code>",
        f"<b>Target</b>  <code>{_esc(chat_title[:45])}</code>",
        f"<b>Error</b>   {_esc(error_type)}",
    ]
    if detail:
        rows.append(f"<b>Detail</b>  {_esc(detail[:120])}")
    return (
        f"⚠️ <b>ALERT</b>  ·  <code>SYSTEM</code>\n"
        f"<blockquote>" + "\n".join(rows) + "</blockquote>\n"
        f"<i>{time_str}</i>"
    )


def build_cleanup_log(user_label: str, removed_count: int, removed_titles: list = None) -> str:
    """Clean modern HTML auto-cleanup card."""
    time_str = datetime.now(IST).strftime("%d %b · %I:%M %p IST")
    text = (
        f"🧹 <b>AUTO-CLEANUP</b>  ·  <code>CLEAN</code>\n"
        f"<blockquote>"
        f"<b>User</b>     <code>{_esc(user_label)}</code>\n"
        f"<b>Removed</b>  <code>{removed_count}</code> failing group(s)"
        f"</blockquote>"
    )
    if removed_titles:
        items = "\n".join(f"• {_esc(t[:40])}" for t in removed_titles[:6])
        more = f"\n<i>+{len(removed_titles) - 6} more</i>" if len(removed_titles) > 6 else ""
        text += f"\n{items}{more}"
    text += f"\n\n<i>{time_str}</i>"
    return text


def build_session_start_log(user_label: str, group_count: int, plan_status: str) -> str:
    """Clean modern HTML session-start card."""
    time_str = datetime.now(IST).strftime("%d %b · %I:%M %p IST")
    return (
        f"🟢 <b>SESSION STARTED</b>  ·  <code>ONLINE</code>\n"
        f"<blockquote>"
        f"<b>User</b>    <code>{_esc(user_label)}</code>\n"
        f"<b>Groups</b>  <code>{group_count}</code> active\n"
        f"<b>Plan</b>    <b>{_esc(plan_status)}</b>"
        f"</blockquote>\n"
        f"<i>{time_str}</i>"
    )


def build_command_summary_log(
    cmd_name: str,
    chat_id,
    ok_cnt: int,
    skip_cnt: int,
    fail_cnt: int,
    lines: list,
) -> str:
    """Modern executive HTML card for owner broadcast .dot command summary (log channel)."""
    time_str = datetime.now(IST).strftime("%d %b %Y · %I:%M %p IST")
    total = ok_cnt + skip_cnt + fail_cnt
    badge = "🟢 ALL OK" if (fail_cnt == 0 and total > 0) else ("🟡 PARTIAL" if ok_cnt > 0 else "🔴 FAILED")
    if total == 0:
        badge = "⚪ EMPTY"

    card = (
        f"⚡ <b>OWNER COMMAND LOG</b>  ·  <code>{_esc(badge)}</code>\n"
        f"<blockquote>"
        f"<b>Command</b>  <code>{_esc(cmd_name)}</code>\n"
        f"<b>Source</b>   <code>{_esc(chat_id)}</code>\n"
        f"<b>Total</b>    <code>{total}</code>  ·  "
        f"<b>OK</b> <code>{ok_cnt}</code>  ·  "
        f"<b>Skip</b> <code>{skip_cnt}</code>  ·  "
        f"<b>Fail</b> <code>{fail_cnt}</code>"
        f"</blockquote>"
    )

    if lines:
        preview = "\n".join(lines[:25])
        more = f"\n<i>...+{len(lines) - 25} more account(s)</i>" if len(lines) > 25 else ""
        card += f"\n\n<b>📋 Account Breakdown</b>\n<blockquote>{preview}{more}</blockquote>"
    else:
        card += "\n\n<i>No connected accounts found.</i>"

    card += f"\n\n<i>Spinify Ads · {time_str}</i>"
    return card


async def send_central_log_return_id(text: str) -> Optional[int]:
    """Send an update log to the central LOG_CHANNEL_ID and return its message_id."""
    from config import LOG_CHANNEL_ID
    import logging
    if not LOG_CHANNEL_ID:
        logging.getLogger(__name__).debug("LOG_CHANNEL_ID is not set — skipping central log")
        return None
    try:
        from config import MAIN_BOT_TOKEN
        if not MAIN_BOT_TOKEN:
            logging.getLogger(__name__).warning("MAIN_BOT_TOKEN is empty — cannot send to log channel")
            return None
        if len(text) > 4096:
            text = text[:4090] + "\n..."
        bot = await _get_log_bot(MAIN_BOT_TOKEN)
        msg = await bot.send_message(chat_id=LOG_CHANNEL_ID, text=text, parse_mode="HTML")
        return msg.message_id
    except Exception as e:
        logging.getLogger(__name__).error(f"Failed to send log with ID: {e}")
        return None


async def delete_central_log_after(message_id: Optional[int], delay_seconds: int = 6) -> None:
    """Auto-delete a sent message from LOG_CHANNEL_ID after delay_seconds."""
    import asyncio
    from config import LOG_CHANNEL_ID, MAIN_BOT_TOKEN
    if not LOG_CHANNEL_ID or not MAIN_BOT_TOKEN or not message_id:
        return
    await asyncio.sleep(max(0, delay_seconds))
    try:
        bot = await _get_log_bot(MAIN_BOT_TOKEN)
        await bot.delete_message(chat_id=LOG_CHANNEL_ID, message_id=message_id)
    except Exception as e:
        logging.getLogger(__name__).debug(f"Failed to auto-delete central log {message_id}: {e}")


async def edit_central_log(message_id: int, text: str) -> bool:
    """Edit a previously sent message in the central LOG_CHANNEL_ID."""
    from config import LOG_CHANNEL_ID
    import logging
    if not LOG_CHANNEL_ID or not message_id:
        return False
    try:
        from config import MAIN_BOT_TOKEN
        if not MAIN_BOT_TOKEN:
            logging.getLogger(__name__).warning("MAIN_BOT_TOKEN is empty — cannot send to log channel")
            return False
        if len(text) > 4096:
            text = text[:4090] + "\n..."
        bot = await _get_log_bot(MAIN_BOT_TOKEN)
        await bot.edit_message_text(chat_id=LOG_CHANNEL_ID, message_id=message_id, text=text, parse_mode="HTML")
        return True
    except Exception as e:
        logging.getLogger(__name__).error(f"Failed to edit central log {message_id}: {e}")
        return False


def build_progress_bar_report(
    user_label: str,
    send_mode: str,
    index: int,
    total: int,
    success_count: int,
    failed_count: int,
    skipped_count: int,
    current_chat_title: Optional[str] = None,
    completed: bool = False,
) -> str:
    """Clean modern HTML cycle progress card."""
    pct = int((index / total) * 100) if total > 0 else 0
    time_str = datetime.now(IST).strftime("%I:%M %p IST")
    header = "✅ <b>CYCLE COMPLETED</b>" if completed else "⏳ <b>CYCLE IN PROGRESS</b>"
    extra = f"  ·  <b>Skipped</b> <code>{skipped_count}</code>" if skipped_count > 0 else ""

    if completed:
        status_line = f"<i>Completed at {time_str}</i>"
    elif current_chat_title:
        status_line = f"<i>Sending to <b>{_esc(current_chat_title[:42])}</b>...</i>"
    else:
        status_line = "<i>Initializing...</i>"

    return (
        f"{header}  ·  <code>{_esc(send_mode.upper())}</code>\n"
        f"<blockquote>"
        f"<b>User</b>       <code>{_esc(user_label)}</code>\n"
        f"<b>Progress</b>   <code>{_bar(pct)}</code> <b>{pct}%</b> ({index}/{total})\n"
        f"<b>Delivered</b>  <code>{success_count}</code>  ·  <b>Cleaned</b> <code>{failed_count}</code>{extra}"
        f"</blockquote>\n"
        f"{status_line}"
    )


from shared.utils import is_system_or_command_message, normalize_text_for_filter




