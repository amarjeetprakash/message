"""Lightweight worker heartbeat watchdog — alerts owner & log channel if workers stop reporting."""

from __future__ import annotations

import asyncio
import logging

from spinify.db.repositories import payments as payments_repo
from spinify.services.notifications import notify_log_channel, notify_owner

logger = logging.getLogger(__name__)


async def run_worker_watchdog(poll_seconds: float = 120.0) -> None:
    """
    Runs alongside the Main Bot process.
    Only alerts if at least one worker heartbeat was previously observed and then all vanish (>3m).
    """
    saw_live_worker = False
    while True:
        try:
            workers = await payments_repo.list_worker_heartbeats()
            if workers:
                saw_live_worker = True
            elif saw_live_worker:
                msg = (
                    "🚨 <b>WORKER DOWN ALERT</b>\n"
                    "<blockquote>No active worker heartbeat received in the last 3 minutes.</blockquote>\n"
                    "<i>Check worker process or container logs.</i>"
                )
                await notify_log_channel(msg, dedupe_key="worker:down", cooldown_seconds=900)
                await notify_owner(msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug(f"Worker watchdog check skipped: {exc}")
        await asyncio.sleep(poll_seconds)
