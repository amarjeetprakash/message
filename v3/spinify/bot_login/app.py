"""Login Bot aiogram 3 application factory."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeDefault, ErrorEvent

from spinify.bot_login.routers import router as login_router
from spinify.core.config import get_settings

logger = logging.getLogger(__name__)


async def register_login_commands(bot: Bot) -> None:
    """Expose only /start in the Login Bot menu."""
    try:
        await bot.set_my_commands(
            [BotCommand(command="start", description="Connect or manage Telegram accounts")],
            scope=BotCommandScopeDefault(),
        )
    except Exception as exc:
        logger.warning(f"Could not register Login Bot commands: {exc}")


def create_login_bot() -> tuple[Bot, Dispatcher]:
    s = get_settings()
    bot = Bot(
        token=s.login_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(login_router)

    @dp.errors()
    async def _on_error(event: ErrorEvent):
        logger.error(f"Unhandled Login Bot error: {event.exception}", exc_info=event.exception)
        return True

    return bot, dp
