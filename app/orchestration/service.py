"""The worker process: schedule the due run, drain the queue, advance what finished."""

import asyncio
import logging
import os
import signal
import socket

import httpx
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging
from app.models import Run
from app.orchestration.daily import COLLECT, DAILY, collect_handler
from app.orchestration.worker import execute_one
from app.orchestration.workflow import advance, schedule_run

logger = logging.getLogger(__name__)
WORKFLOWS = {"daily": DAILY, "manual": DAILY}
IDLE_SECONDS = 5


def owner_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def advance_active(engine: Engine) -> None:
    """Give every unfinished run a chance to move on, including ones we did not touch."""
    with Session(engine) as session:
        runs = list(session.scalars(select(Run).where(Run.status == "running")))
        for run in runs:
            advance(session, run, WORKFLOWS[run.workflow])


async def cycle(engine: Engine, *, client, owner: str, interval_hours: int) -> bool:
    """One pass: start the due run, work the queue empty, advance runs. True if it worked."""
    with Session(engine) as session:
        schedule_run(session, workflow="daily", stages=DAILY, interval_hours=interval_hours)
    handlers = {COLLECT: collect_handler(client)}
    worked = False
    while await execute_one(engine, owner=owner, handlers=handlers) is not None:
        worked = True
        advance_active(engine)
    advance_active(engine)
    return worked


async def serve(settings: Settings) -> None:
    engine = build_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    owner = owner_name()
    logger.info("Worker started owner=%s", owner)
    try:
        async with httpx.AsyncClient(
            timeout=10, max_redirects=5, headers={"User-Agent": "OpportunityEngine/0.1"}
        ) as client:
            while not stop.is_set():
                try:
                    await cycle(
                        engine,
                        client=client,
                        owner=owner,
                        interval_hours=settings.collection_interval_hours,
                    )
                except Exception as exc:
                    logger.error("Cycle failed error_type=%s", type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=IDLE_SECONDS)
                except TimeoutError:
                    pass
    finally:
        engine.dispose()
        logger.info("Worker stopped owner=%s", owner)


def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
