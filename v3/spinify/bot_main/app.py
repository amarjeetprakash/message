"""Main Bot aiogram 3 application factory."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, ErrorEvent

from spinify.bot_login.routers import router as login_router
from spinify.bot_main.middlewares import MaintenanceAndThrottleMiddleware, ProfileCaptureMiddleware
from spinify.bot_main.routers import accounts, activity, admin, ads, billing, groups, settings, start, support
from spinify.core.config import get_settings

logger = logging.getLogger(__name__)


async def register_bot_commands(bot: Bot) -> None:
    """Expose only /start to regular users and slash admin commands strictly to OWNER_ID."""
    try:
        await bot.set_my_commands(
            [BotCommand(command="start", description="Open control panel")],
            scope=BotCommandScopeDefault(),
        )
        owner_id = get_settings().owner_id
        if owner_id:
            await bot.set_my_commands(
                [
                    BotCommand(command="start", description="Open control panel"),
                    BotCommand(command="admin", description="Open Admin Panel"),
                    BotCommand(command="stats", description="Live SaaS stats"),
                    BotCommand(command="health", description="System health & workers"),
                    BotCommand(command="upgrade", description="Grant days: /upgrade <uid> <days>"),
                    BotCommand(command="setgrouplimit", description="All-users cap: /setgrouplimit <prem> [free]"),
                    BotCommand(command="generate", description="Generate promo codes"),
                    BotCommand(command="approve", description="Approve payment order"),
                    BotCommand(command="reject", description="Reject payment order"),
                    BotCommand(command="nightmode", description="Set night mode: auto|on|off"),
                    BotCommand(command="maintenance", description="Toggle maintenance: on|off"),
                    BotCommand(command="broadcast", description="Broadcast HTML message"),
                    BotCommand(command="setallpfp", description="Reply photo: update all PFPs"),
                ],
                scope=BotCommandScopeChat(chat_id=owner_id),
            )
    except Exception as exc:
        logger.warning(f"Could not register Telegram command menus: {exc}")


def create_main_bot() -> tuple[Bot, Dispatcher]:
    s = get_settings()
    bot = Bot(
        token=s.main_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dp = Dispatcher(storage=MemoryStorage())

    dp.update.middleware(ProfileCaptureMiddleware())
    dp.message.middleware(MaintenanceAndThrottleMiddleware())
    dp.callback_query.middleware(MaintenanceAndThrottleMiddleware())

    for r in (
        start.router,
        login_router,
        accounts.router,
        groups.router,
        ads.router,
        settings.router,
        activity.router,
        billing.router,
        support.router,
        admin.router,
    ):
        dp.include_router(r)

    @dp.errors()
    async def _on_error(event: ErrorEvent):
        logger.error(f"Unhandled bot error: {event.exception}", exc_info=event.exception)
        return True

    return bot, dp
