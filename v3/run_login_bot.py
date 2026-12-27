"""Run the Spinify V3 Login Bot standalone."""

from __future__ import annotations

import asyncio

from spinify.bot_login.app import create_login_bot, register_login_commands
from spinify.bot_login.routers import cleanup_all_pending_clients
from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import close_database, init_database
from spinify.core.logging import setup_logging


async def main() -> None:
    s = get_settings()
    logger = setup_logging(s.log_level, "login_bot")
    s.validate_for("login_bot")
    await init_database()
    bot, dp = create_login_bot()
    await register_login_commands(bot)
    try:
        logger.info("Starting Login Bot polling...")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await cleanup_all_pending_clients()
        await bot.session.close()
        await get_cache().close()
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
