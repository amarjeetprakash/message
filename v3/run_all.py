"""Run Main Bot, Login Bot, and WorkerManager together in one clean asyncio process."""

from __future__ import annotations

import asyncio
import signal

from spinify.bot_login.app import create_login_bot, register_login_commands
from spinify.bot_login.routers import cleanup_all_pending_clients
from spinify.bot_main.app import create_main_bot, register_bot_commands
from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import close_database, init_database
from spinify.core.logging import setup_logging
from spinify.engine.manager import WorkerManager


async def main() -> None:
    s = get_settings()
    logger = setup_logging(s.log_level, "spinify_v3")
    s.validate_for("all")
    await init_database()

    main_bot, main_dp = create_main_bot()
    await register_bot_commands(main_bot)
    login_bot, login_dp = create_login_bot()
    await register_login_commands(login_bot)
    worker = WorkerManager()

    stop_event = asyncio.Event()

    def _shutdown() -> None:
        worker.stop()
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _shutdown)
        except NotImplementedError:
            pass

    logger.info("Launching Main Bot + Login Bot + WorkerManager...")
    tasks = [
        asyncio.create_task(main_dp.start_polling(main_bot, handle_signals=False), name="main_bot"),
        asyncio.create_task(login_dp.start_polling(login_bot, handle_signals=False), name="login_bot"),
        asyncio.create_task(worker.run(), name="worker_manager"),
    ]

    try:
        await asyncio.gather(*tasks)
    except (KeyboardInterrupt, asyncio.CancelledError):
        _shutdown()
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await cleanup_all_pending_clients()
        await main_bot.session.close()
        await login_bot.session.close()
        await get_cache().close()
        await close_database()
        logger.info("Spinify V3 stopped cleanly.")


if __name__ == "__main__":
    asyncio.run(main())
