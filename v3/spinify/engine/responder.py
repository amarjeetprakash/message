"""Smart DM auto-responder with per-sender cooldown to prevent spam loops."""

from __future__ import annotations

import logging
import time
from typing import Dict

from telethon import events

from spinify.db.repositories import config as config_repo

logger = logging.getLogger(__name__)


class DMAutoResponder:
    COOLDOWN_SECONDS = 6 * 3600  # 6 hours per sender

    def __init__(self, user_id: int, phone: str) -> None:
        self.user_id = user_id
        self.phone = phone
        self._last_replied: Dict[int, float] = {}

    def attach(self, client) -> None:
        @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
        async def _on_dm(event):
            try:
                sender = await event.get_sender()
                if not sender or getattr(sender, "bot", False) or getattr(sender, "is_self", False):
                    return
                sender_id = int(sender.id)
                now = time.monotonic()
                if now - self._last_replied.get(sender_id, 0.0) < self.COOLDOWN_SECONDS:
                    return

                cfg = await config_repo.get_user_config(self.user_id)
                if not cfg.get("auto_reply_enabled"):
                    return
                reply_text = (cfg.get("auto_reply_text") or "").strip()
                if not reply_text:
                    return

                self._last_replied[sender_id] = now
                if len(self._last_replied) > 2000:
                    cutoff = now - self.COOLDOWN_SECONDS
                    self._last_replied = {k: v for k, v in self._last_replied.items() if v >= cutoff}

                await event.reply(reply_text)
            except Exception as exc:
                logger.debug(f"[{self.user_id}/{self.phone}] DM auto-reply skipped: {exc}")
