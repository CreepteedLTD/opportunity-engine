"""One task at a time: claim it, keep the lease alive, then commit work and result together."""

import asyncio
import logging
import uuid

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models import Task
from app.orchestration.queue import LEASE_SECONDS, claim, complete, fail, heartbeat

logger = logging.getLogger(__name__)


class LeaseLost(Exception):
    """Another worker took the task; stop and throw away whatever we produced."""


async def _renew(
    engine: Engine, task_id: uuid.UUID, *, owner: str, lease_seconds: int, every: float
):
    while True:
        await asyncio.sleep(every)
        held = await asyncio.to_thread(_renew_once, engine, task_id, owner, lease_seconds)
        if not held:
            raise LeaseLost()


def _renew_once(engine: Engine, task_id: uuid.UUID, owner: str, lease_seconds: int) -> bool:
    with Session(engine) as session:
        task = session.get(Task, task_id)
        return task is not None and heartbeat(
            session, task, owner=owner, lease_seconds=lease_seconds
        )


async def execute_one(
    engine: Engine,
    *,
    owner: str,
    handlers: dict,
    lease_seconds: int = LEASE_SECONDS,
    heartbeat_seconds: float | None = None,
) -> uuid.UUID | None:
    """Run the next due task. Returns None when the queue has nothing to do."""
    with Session(engine) as claiming:
        claimed = claim(claiming, owner=owner, lease_seconds=lease_seconds)
        task_id = claimed.id if claimed else None
        claiming.commit()
    if task_id is None:
        return None

    with Session(engine) as session:
        task = session.get(Task, task_id)
        handler = handlers.get(task.kind)
        if handler is None:
            fail(session, task, owner=owner, error=f"No handler for {task.kind}", retryable=False)
            return task_id
        renewal = asyncio.ensure_future(
            _renew(
                engine,
                task_id,
                owner=owner,
                lease_seconds=lease_seconds,
                every=heartbeat_seconds or lease_seconds / 3,
            )
        )
        work = asyncio.ensure_future(handler(session, task))
        try:
            done, _ = await asyncio.wait(
                [work, renewal], timeout=task.timeout_s, return_when=asyncio.FIRST_COMPLETED
            )
            if not done:
                raise TimeoutError(f"timeout after {task.timeout_s}s")
            if renewal in done:
                renewal.result()  # raises LeaseLost
            output = work.result()
        except BaseException as exc:
            work.cancel()
            session.rollback()
            if isinstance(exc, LeaseLost):
                logger.warning("Lease lost task=%s owner=%s", task.key, owner)
                return task_id
            reason = "timeout" if isinstance(exc, TimeoutError) else f"{type(exc).__name__}: {exc}"
            fail(session, task, owner=owner, error=reason)
            if not isinstance(exc, Exception):
                raise
            return task_id
        finally:
            renewal.cancel()
        if not complete(session, task, owner=owner, output=output or {}):
            logger.warning("Result discarded, lease lost task=%s owner=%s", task.key, owner)
    return task_id
