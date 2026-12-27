"""Run the Spinify V3 Main Bot standalone."""

from __future__ import annotations

import asyncio

from spinify.bot_main.app import create_main_bot, register_bot_commands
from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import close_database, init_database
from spinify.core.logging import setup_logging
from spinify.core.watchdog import run_worker_watchdog


async def main() -> None:
    s = get_settings()
    logger = setup_logging(s.log_level, "main_bot")
    s.validate_for("main_bot")
    await init_database()
    bot, dp = create_main_bot()
    await register_bot_commands(bot)
    watchdog_task = asyncio.create_task(run_worker_watchdog(), name="worker_watchdog")
    try:
        logger.info("Starting Main Bot polling...")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        watchdog_task.cancel()
        await bot.session.close()
        await get_cache().close()
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
