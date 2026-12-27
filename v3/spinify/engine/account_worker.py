"""Single-account Telethon worker loop (replaces legacy 1,939-line sender.py)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import List

from telethon.errors import FloodWaitError, PeerFloodError

from spinify.core.config import get_settings
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import groups as groups_repo
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.engine.action_executor import process_pending_actions
from spinify.engine.antiban import AdaptiveDelayController
from spinify.engine.client_factory import build_telethon_client
from spinify.engine.responder import DMAutoResponder
from spinify.engine.scheduling import (
    compute_cycle_interval_seconds,
    is_night_mode,
    order_groups,
    select_ad_for_step,
)
from spinify.services.error_mapper import is_ad_level_failure, is_fatal_session_error, map_telegram_error
from spinify.services.formatting import is_system_message
from spinify.services.log_formatter import (
    fmt_flood_wait,
    fmt_group_auto_removed,
    fmt_peer_flood,
    fmt_send_failure,
    fmt_session_fatal,
)
from spinify.services.notifications import notify_log_channel, notify_user

logger = logging.getLogger(__name__)


class AccountWorker:
    def __init__(self, session_doc: dict, connect_semaphore: asyncio.Semaphore) -> None:
        self.session_doc = session_doc
        self.user_id = int(session_doc["user_id"])
        self.phone = str(session_doc["phone"])
        self._sem = connect_semaphore
        self._stop_event = asyncio.Event()
        self._restart_requested = False
        self.client = None
        self.processed_actions = 0

        s = get_settings()
        self.delay = AdaptiveDelayController(
            base_gap=s.group_gap_seconds,
            jitter_min=s.send_jitter_min,
            jitter_max=s.send_jitter_max,
        )
        self._responder = DMAutoResponder(self.user_id, self.phone)

    def stop(self) -> None:
        self._stop_event.set()

    def request_restart(self) -> None:
        self._restart_requested = True

    async def _sleep(self, seconds: float) -> bool:
        """Sleep interruptibly. Returns True if stop was requested."""
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.1, seconds))
            return True
        except asyncio.TimeoutError:
            return False

    async def _connect(self) -> bool:
        s = get_settings()
        async with self._sem:
            try:
                self.client = build_telethon_client(self.session_doc)
                await self.client.connect()
                if not await self.client.is_user_authorized():
                    fails = await sessions_repo.mark_auth_failed(self.user_id, self.phone, "Unauthorized session")
                    if fails >= s.worker_auth_fail_max:
                        await sessions_repo.mark_disabled(self.user_id, self.phone, "Session unauthorized")
                        await notify_user(
                            self.user_id,
                            f"⚠️ <b>Session Disconnected</b>\nYour account <code>{self.phone}</code> needs to be reconnected via the Login Bot.",
                        )
                    return False

                self._responder.attach(self.client)
                await sessions_repo.reset_auth_fails(self.user_id, self.phone)
                await sessions_repo.update_session_activity(self.user_id, self.phone)
                # Prime dialogs once so existing supergroup peer IDs resolve cleanly without false ENTITY_NOT_FOUND
                try:
                    async for _ in self.client.iter_dialogs(limit=500):
                        pass
                except Exception as dial_exc:
                    logger.debug(f"[{self.user_id}/{self.phone}] Dialog prime warning: {dial_exc}")
                logger.info(f"[{self.user_id}/{self.phone}] Connected and authorized.")
                return True
            except Exception as exc:
                mapped = map_telegram_error(exc)
                logger.warning(f"[{self.user_id}/{self.phone}] Connect failed: {mapped['display_message']}")
                if is_fatal_session_error(exc):
                    await sessions_repo.mark_disabled(self.user_id, self.phone, mapped["display_message"])
                else:
                    await sessions_repo.mark_auth_failed(self.user_id, self.phone, mapped["display_message"])
                return False

    async def _disconnect(self) -> None:
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None

    async def _fetch_saved_ads(self) -> List:
        ads = []
        async for msg in self.client.iter_messages("me", limit=50):
            if is_system_message(msg):
                continue
            has_text = bool((getattr(msg, "text", None) or "").strip())
            has_media = bool(getattr(msg, "media", None))
            if has_text or has_media:
                ads.append(msg)
        ads.reverse()  # oldest -> newest for predictable rotation
        return ads

    async def _poll_actions_loop(self) -> None:
        interval = get_settings().worker_action_poll_interval
        while not self._stop_event.is_set() and not self._restart_requested:
            try:
                if self.client and self.client.is_connected():
                    n = await process_pending_actions(self.client, self.user_id, self.phone, worker=self)
                    self.processed_actions += n
            except Exception as exc:
                logger.debug(f"[{self.user_id}/{self.phone}] Action poll error: {exc}")
            if await self._sleep(interval):
                break

    async def _send_cycle(self) -> None:
        session = await sessions_repo.get_session(self.user_id, self.phone)
        if not session or not session.get("connected") or session.get("paused"):
            return

        if self.delay.is_in_cooldown():
            return

        global_cfg = await config_repo.get_global_settings()
        if global_cfg.get("maintenance_mode"):
            return
        night = is_night_mode(global_cfg)

        user_cfg = await config_repo.get_user_config(self.user_id)
        is_prem = await plans_repo.is_plan_active(self.user_id)

        # Check daily anti-ban send cap before starting cycle
        daily_cap = int(user_cfg.get("daily_send_cap", get_settings().daily_send_cap_default))
        if daily_cap > 0:
            sent_today = await logs_repo.count_sends_last_24h(self.user_id, phone=self.phone)
            if sent_today >= daily_cap:
                logger.info(f"[{self.user_id}/{self.phone}] Daily send cap reached ({sent_today}/{daily_cap}).")
                return

        # Tune base gap, warm-up & slow night-mode pacing dynamically (keeps sending overnight, just slower)
        base_gap = int(user_cfg.get("group_gap_sec") or get_settings().group_gap_seconds)
        self.delay.base_gap = max(10, base_gap) if is_prem else max(25, base_gap)
        night_mult = get_settings().night_mode_speed_multiplier if night else 1.0
        self.delay.warmup_multiplier = (1.6 if user_cfg.get("warmup_mode") else 1.0) * night_mult

        groups = await groups_repo.get_user_groups(self.user_id, phone=self.phone, enabled_only=True)
        if not groups:
            return

        ads = await self._fetch_saved_ads()
        if not ads:
            return

        send_mode = user_cfg.get("send_mode", "sequential")
        copy_mode = bool(user_cfg.get("copy_mode", False))
        shuffle = bool(user_cfg.get("shuffle_mode", False))
        ordered = order_groups(groups, mode=send_mode, shuffle=shuffle)
        msg_index = int(session.get("current_msg_index", 0))

        # Auto-prune stale failing groups (24h+) and resume temporary account-paused groups
        await groups_repo.remove_stale_failing_groups(self.user_id, hours=24)
        await groups_repo.resume_account_paused_groups(self.user_id, phone=self.phone)

        bad_ad_ids: set[int] = set()

        for g_idx, group in enumerate(ordered):
            if self._stop_event.is_set() or self._restart_requested:
                break
            valid_ads = [a for a in ads if a.id not in bad_ad_ids]
            if not valid_ads:
                break
            chat_id = int(group["chat_id"])
            chat_title = str(group.get("chat_title") or chat_id)
            ad_msg, next_idx = select_ad_for_step(valid_ads, send_mode, msg_index)

            try:
                topic_id = group.get("topic_id")
                if copy_mode:
                    await self.client.send_message(chat_id, ad_msg, reply_to=topic_id)
                else:
                    try:
                        await self.client.forward_messages(chat_id, ad_msg)
                    except Exception as fwd_exc:
                        fwd_raw = str(fwd_exc).upper()
                        fwd_mapped = map_telegram_error(fwd_exc)
                        # Fallback to copy send if forwarding itself is restricted or invalid for this ad/group
                        if (
                            fwd_mapped["error_code"] == "MESSAGE_DELETED"
                            or "FORWARDS_RESTRICTED" in fwd_raw
                            or "CHAT_FORWARDS_RESTRICTED" in fwd_raw
                        ):
                            await self.client.send_message(chat_id, ad_msg, reply_to=topic_id)
                        else:
                            raise

                msg_index = next_idx
                await sessions_repo.update_current_msg_index(self.user_id, self.phone, msg_index)
                await groups_repo.clear_group_fail(self.user_id, chat_id, phone=self.phone)
                await logs_repo.log_send(self.user_id, chat_id, ad_msg.id, status="success", phone=self.phone)
                self.delay.on_success()

            except FloodWaitError as fw:
                padded = self.delay.on_flood_wait(int(fw.seconds))
                await logs_repo.log_send(
                    self.user_id, chat_id, ad_msg.id,
                    status="flood_wait", error=f"FLOOD_WAIT: Waiting {fw.seconds}s", phone=self.phone,
                )
                await logs_repo.log_event(
                    "error", f"FloodWait {fw.seconds}s on {self.phone}, cooling down {padded}s",
                    user_id=self.user_id, phone=self.phone,
                )
                await notify_log_channel(
                    fmt_flood_wait(self.user_id, self.phone, int(fw.seconds), padded, chat_id),
                    dedupe_key=f"fw:{self.user_id}:{self.phone}",
                    cooldown_seconds=300,
                )
                limit = get_settings().flood_auto_pause_limit
                if self.delay.should_auto_pause(limit=limit):
                    await sessions_repo.set_session_paused(self.user_id, self.phone, True)
                    await logs_repo.log_event(
                        "account", f"Auto-paused {self.phone} after {limit} FloodWaits in 1h",
                        user_id=self.user_id, phone=self.phone,
                    )
                    if user_cfg.get("notifications_enabled", True):
                        await notify_user(
                            self.user_id,
                            f"⏸ <b>Account Auto-Paused for Safety</b>\n"
                            f"<code>{self.phone}</code> hit {limit} FloodWaits in 1 hour. "
                            f"Resume when ready from <b>Accounts</b>.",
                        )
                break

            except PeerFloodError:
                until = self.delay.on_peer_flood(cooldown_hours=2)
                await logs_repo.log_send(
                    self.user_id, chat_id, ad_msg.id,
                    status="peer_flood", error="PEER_FLOOD: Account temporarily restricted", phone=self.phone,
                )
                await logs_repo.log_event(
                    "error", f"PeerFlood on {self.phone}, paused until {until.strftime('%H:%M UTC')}",
                    user_id=self.user_id, phone=self.phone,
                )
                await notify_log_channel(
                    fmt_peer_flood(self.user_id, self.phone, until),
                    dedupe_key=f"pf:{self.user_id}:{self.phone}",
                    cooldown_seconds=1800,
                )
                if user_cfg.get("notifications_enabled", True):
                    await notify_user(
                        self.user_id,
                        f"⚠️ <b>Temporary Restriction</b>\nAccount <code>{self.phone}</code> hit PeerFlood and is cooling down for 2 hours to stay safe.",
                    )
                break

            except Exception as exc:
                mapped = map_telegram_error(exc)
                if is_fatal_session_error(exc):
                    await sessions_repo.mark_disabled(self.user_id, self.phone, mapped["display_message"])
                    await notify_log_channel(
                        fmt_session_fatal(self.user_id, self.phone, mapped["error_code"], mapped["display_message"]),
                        dedupe_key=f"fatal:{self.user_id}:{self.phone}:{mapped['error_code']}",
                        cooldown_seconds=3600,
                    )
                    self.stop()
                    break

                # Bad/deleted/empty ad message — drop it for this cycle, NEVER blame or remove the group
                if is_ad_level_failure(mapped["error_code"]):
                    bad_ad_ids.add(ad_msg.id)
                    await logs_repo.log_send(
                        self.user_id, chat_id, ad_msg.id,
                        status="skipped", error=f"{mapped['error_code']}: {mapped['display_message']}", phone=self.phone,
                    )
                    continue

                # Temporary group slowmode — skip safely without removing or penalizing the group
                if mapped["error_code"] == "SLOWMODE_WAIT":
                    await logs_repo.log_send(
                        self.user_id, chat_id, ad_msg.id,
                        status="skipped", error=f"{mapped['error_code']}: {mapped['display_message']}", phone=self.phone,
                    )
                    continue

                fail_scope = await groups_repo.mark_group_failing(
                    self.user_id, chat_id, mapped["error_code"], phone=self.phone
                )
                if fail_scope == "removed":
                    await logs_repo.log_send(
                        self.user_id, chat_id, ad_msg.id,
                        status="removed", error=f"{mapped['error_code']}: Auto-removed after repeated failures", phone=self.phone,
                    )
                    await notify_log_channel(
                        fmt_group_auto_removed(
                            user_id=self.user_id,
                            phone=self.phone,
                            chat_id=chat_id,
                            chat_title=chat_title,
                            error_code=mapped["error_code"],
                            fail_count=groups_repo.AUTO_REMOVE_FAIL_THRESHOLD,
                        ),
                    )
                    continue

                await logs_repo.log_send(
                    self.user_id, chat_id, ad_msg.id,
                    status="failed", error=f"{mapped['error_code']}: {mapped['display_message']}", phone=self.phone,
                )
                await notify_log_channel(
                    fmt_send_failure(
                        user_id=self.user_id,
                        phone=self.phone,
                        chat_id=chat_id,
                        chat_title=chat_title,
                        error_code=mapped["error_code"],
                        display_message=mapped["display_message"],
                        fail_scope=fail_scope,
                        fix_hint=mapped.get("fix_hint"),
                    ),
                    dedupe_key=f"fail:{self.user_id}:{chat_id}:{mapped['error_code']}",
                    cooldown_seconds=900,
                )
                if fail_scope == "group":
                    logger.debug(f"[{self.user_id}/{self.phone}] Group {chat_id} paused: {mapped['error_code']}")

            # Adaptive humanized gap before next group (except after last)
            if g_idx < len(ordered) - 1:
                sleep_s = self.delay.next_delay()
                if send_mode == "batch" and (g_idx + 1) % 5 == 0:
                    sleep_s += float(user_cfg.get("message_gap_sec") or get_settings().message_gap_seconds)
                if await self._sleep(sleep_s):
                    break

    async def run(self) -> None:
        while not self._stop_event.is_set():
            self._restart_requested = False
            ok = await self._connect()
            if not ok:
                break

            action_task = asyncio.create_task(self._poll_actions_loop())
            try:
                while not self._stop_event.is_set() and not self._restart_requested:
                    global_cfg = await config_repo.get_global_settings()
                    night = is_night_mode(global_cfg)

                    if self.delay.is_in_cooldown():
                        wait = min(600, max(10.0, self.delay.remaining_cooldown()))
                        if await self._sleep(wait):
                            break
                        continue

                    try:
                        await self._send_cycle()
                    except Exception as exc:
                        logger.error(f"[{self.user_id}/{self.phone}] Cycle error: {exc}", exc_info=True)

                    user_cfg = await config_repo.get_user_config(self.user_id)
                    is_prem = await plans_repo.is_plan_active(self.user_id)
                    interval_s = compute_cycle_interval_seconds(user_cfg, is_prem, night_mode=night)
                    if await self._sleep(interval_s):
                        break
            finally:
                action_task.cancel()
                try:
                    await action_task
                except asyncio.CancelledError:
                    pass
                await self._disconnect()

            if not self._restart_requested:
                break
            await self._sleep(2.0)
