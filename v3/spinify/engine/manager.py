"""WorkerManager — supervises all AccountWorker tasks with graceful shutdown & heartbeats."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from datetime import datetime, timedelta
from typing import Dict, Tuple

from spinify.core.config import get_settings
from spinify.db.repositories import payments as payments_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.engine.account_worker import AccountWorker
from spinify.services.log_formatter import fmt_worker_started
from spinify.services.notifications import notify_log_channel

logger = logging.getLogger(__name__)


class WorkerManager:
    def __init__(self, worker_id: str | None = None) -> None:
        s = get_settings()
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.workers: Dict[Tuple[int, str], AccountWorker] = {}
        self.tasks: Dict[Tuple[int, str], asyncio.Task] = {}
        self._sem = asyncio.Semaphore(s.worker_max_concurrent_connects)
        self._stop_event = asyncio.Event()

    def stop(self) -> None:
        self._stop_event.set()
        for w in self.workers.values():
            w.stop()

    async def sync_sessions(self) -> None:
        s = get_settings()
        sessions = await sessions_repo.get_all_connected_sessions()
        active_keys = set()
        now = datetime.utcnow()
        cooldown = timedelta(hours=s.worker_auth_cooldown_hours)

        for doc in sessions:
            key = (int(doc["user_id"]), str(doc["phone"]))
            active_keys.add(key)

            last_fail = doc.get("last_auth_fail")
            if last_fail and isinstance(last_fail, datetime) and (now - last_fail) < cooldown:
                if int(doc.get("auth_fail_count", 0)) >= s.worker_auth_fail_max:
                    continue

            task = self.tasks.get(key)
            if task and not task.done():
                continue

            worker = AccountWorker(doc, self._sem)
            self.workers[key] = worker
            self.tasks[key] = asyncio.create_task(worker.run(), name=f"acct-{key[0]}-{key[1]}")

        # Stop workers for disconnected/removed sessions
        for key in list(self.workers.keys()):
            if key not in active_keys:
                self.workers[key].stop()
                self.workers.pop(key, None)
                t = self.tasks.pop(key, None)
                if t and not t.done():
                    t.cancel()

    async def run(self) -> None:
        s = get_settings()
        logger.info(f"WorkerManager '{self.worker_id}' starting...")
        await self.sync_sessions()
        await notify_log_channel(fmt_worker_started(self.worker_id, len(self.workers)))

        while not self._stop_event.is_set():
            try:
                await self.sync_sessions()
                total_actions = sum(w.processed_actions for w in self.workers.values())
                await payments_repo.upsert_worker_heartbeat(
                    self.worker_id,
                    active_accounts=len(self.workers),
                    processed_actions=total_actions,
                )
            except Exception as exc:
                logger.error(f"WorkerManager sync error: {exc}")

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=s.worker_sync_interval)
            except asyncio.TimeoutError:
                pass

        # Graceful shutdown
        logger.info("WorkerManager shutting down active account workers...")
        for w in self.workers.values():
            w.stop()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.workers.clear()
        self.tasks.clear()
        logger.info("WorkerManager stopped cleanly.")
