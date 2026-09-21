"""Persistent-cadence collection worker; restart-safe due checks under the shared lock."""

import asyncio
import logging
import signal
from datetime import UTC, datetime, timedelta

from app.collectors.base import CollectionContext
from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging
from app.services.collection_runs import CollectionBusy, execute_run
from app.sources.catalog import implemented_discovery_keys


async def tick(engine, settings):
    now = datetime.now(UTC)
    keys = implemented_discovery_keys()
    context = CollectionContext(
        since=now - timedelta(hours=48),
        until=now,
        country=settings.collection_country,
        max_results=settings.collection_limit,
    )
    with engine.connect() as connection:
        return await execute_run(
            connection,
            keys,
            context,
            trigger="scheduled",
            interval_hours=settings.collection_interval_hours,
        )


async def serve(settings):
    engine = build_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    logger = logging.getLogger(__name__)
    try:
        while not stop.is_set():
            try:
                result = await tick(engine, settings)
                if result:
                    logger.info(
                        "Scheduled collection finished status=%s run=%s",
                        result["status"],
                        result["id"],
                    )
            except CollectionBusy:
                logger.info("Collection busy; will check again on next tick")
            except Exception as exc:
                logger.error("Scheduled collection unavailable error_type=%s", type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=60)
            except TimeoutError:
                pass
    finally:
        engine.dispose()


def main():
    settings = Settings()
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
