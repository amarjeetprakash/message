"""Run the Spinify V3 Telethon WorkerManager standalone."""

from __future__ import annotations

import asyncio
import signal

from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import close_database, init_database
from spinify.core.logging import setup_logging
from spinify.engine.manager import WorkerManager


async def main() -> None:
    s = get_settings()
    logger = setup_logging(s.log_level, "worker")
    s.validate_for("worker")
    await init_database()

    manager = WorkerManager()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, manager.stop)
        except NotImplementedError:
            pass

    try:
        await manager.run()
    finally:
        await get_cache().close()
        await close_database()
        logger.info("Worker exited cleanly.")


if __name__ == "__main__":
    asyncio.run(main())
