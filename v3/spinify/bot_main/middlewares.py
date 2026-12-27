"""Main Bot middlewares: profile capture, maintenance gate, callback throttle, error boundary."""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from spinify.core.security import is_owner
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import users as users_repo

logger = logging.getLogger(__name__)


class ProfileCaptureMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user and not user.is_bot:
            try:
                await users_repo.ensure_user(
                    user.id,
                    username=user.username,
                    first_name=user.first_name,
                    last_name=user.last_name,
                )
            except Exception as exc:
                logger.debug(f"Profile capture skipped: {exc}")
        return await handler(event, data)


class MaintenanceAndThrottleMiddleware(BaseMiddleware):
    def __init__(self, min_callback_gap: float = 0.25) -> None:
        self._min_gap = min_callback_gap
        self._last_hit: Dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user and not user.is_bot and not is_owner(user.id):
            # Soft callback rate limit to avoid double-taps
            if isinstance(event, CallbackQuery):
                now = time.monotonic()
                prev = self._last_hit.get(user.id, 0.0)
                if now - prev < self._min_gap:
                    await event.answer()
                    return None
                self._last_hit[user.id] = now

            try:
                gcfg = await config_repo.get_global_settings()
                if gcfg.get("maintenance_mode"):
                    msg_text = "🔧 <b>Scheduled Maintenance</b>\nWe're upgrading the platform. Please check back shortly."
                    if isinstance(event, CallbackQuery):
                        await event.answer("Maintenance mode is active.", show_alert=True)
                    elif isinstance(event, Message):
                        await event.answer(msg_text)
                    return None
            except Exception:
                pass

        return await handler(event, data)
