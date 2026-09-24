"""Stages are plain functions that enqueue tasks; the run row records how far it got."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Run, Task
from app.orchestration.queue import start_run

UNFINISHED = ("pending", "running")


@dataclass(frozen=True)
class Stage:
    name: str
    plan: Callable[[Session, Run], None]


def advance(session: Session, run: Run, stages: list[Stage]) -> Run:
    """Move a finished stage on to the next one. Safe to call from several workers."""
    session.refresh(run, with_for_update=True)
    if run.stage is None:
        return run
    names = [stage.name for stage in stages]
    unfinished = session.scalar(
        select(func.count())
        .select_from(Task)
        .where(Task.run_id == run.id, Task.status.in_(UNFINISHED))
    )
    if unfinished:
        session.commit()
        return run
    while True:
        following = names.index(run.stage) + 1
        if following == len(names):
            died = session.scalar(
                select(func.count())
                .select_from(Task)
                .where(Task.run_id == run.id, Task.status == "dead")
            )
            run.stage = None
            run.status = "partial" if died else "succeeded"
            run.finished_at = func.now()
            break
        run.stage = names[following]
        stages[following].plan(session, run)
        session.flush()
        planned = session.scalar(
            select(func.count())
            .select_from(Task)
            .where(Task.run_id == run.id, Task.status.in_(UNFINISHED))
        )
        if planned:
            break
    session.commit()
    session.refresh(run)
    return run


def slot_key(workflow: str, now: datetime, interval_hours: int) -> str:
    """Name the current window, so every worker computes the same run key."""
    start = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    start = start.replace(hour=start.hour - start.hour % interval_hours)
    return f"{workflow}:{start:%Y-%m-%dT%H:%M}Z"


def schedule_run(
    session: Session,
    *,
    workflow: str,
    stages: list[Stage],
    interval_hours: int,
    now: datetime | None = None,
    params: dict | None = None,
    budget_usd: float = 0,
) -> Run | None:
    """Start this window's run. None means another worker already started it."""
    key = slot_key(workflow, now or datetime.now(UTC), interval_hours)
    if session.scalar(select(Run.id).where(Run.key == key)):
        return None
    run = start_run(session, workflow=workflow, key=key, stage=stages[0].name)
    run.params = params or {}
    run.budget_usd = Decimal(str(budget_usd))
    session.flush()
    stages[0].plan(session, run)
    session.commit()
    return run
