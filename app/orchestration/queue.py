"""Task queue: leases keep a claimed task private until it finishes or its worker dies."""

import random
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Run, Task

LEASE_SECONDS = 60


def start_run(session: Session, *, workflow: str, key: str, stage: str | None = None) -> Run:
    """Create the run for this key, or return the one another worker already created."""
    session.execute(
        insert(Run)
        .values(id=uuid.uuid4(), workflow=workflow, key=key, stage=stage, params={})
        .on_conflict_do_nothing(index_elements=[Run.key])
    )
    return session.scalar(select(Run).where(Run.key == key))


def enqueue(
    session: Session,
    run: Run,
    *,
    kind: str,
    key: str,
    input: dict,
    max_attempts: int = 3,
    timeout_s: int = 45,
) -> None:
    """Add a task unless its key already exists; repeated calls are harmless."""
    session.execute(
        insert(Task)
        .values(
            id=uuid.uuid4(),
            run_id=run.id,
            kind=kind,
            key=key,
            input=input,
            max_attempts=max_attempts,
            timeout_s=timeout_s,
        )
        .on_conflict_do_nothing(index_elements=[Task.key])
    )


def claim(session: Session, *, owner: str, lease_seconds: int = LEASE_SECONDS) -> Task | None:
    """Take one due task, or one whose owner stopped renewing its lease."""
    candidate = (
        select(Task.id)
        .where(
            ((Task.status == "pending") & (Task.run_after <= func.now()))
            | ((Task.status == "running") & (Task.lease_expires_at < func.now()))
        )
        .order_by(Task.run_after)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    return session.scalar(
        update(Task)
        .where(Task.id == candidate)
        .values(
            status="running",
            lease_owner=owner,
            lease_expires_at=func.now() + timedelta(seconds=lease_seconds),
            attempts=Task.attempts + 1,
        )
        .returning(Task)
        .execution_options(synchronize_session=False)
    )


def heartbeat(
    session: Session, task: Task, *, owner: str, lease_seconds: int = LEASE_SECONDS
) -> bool:
    """Extend the lease. False means another worker owns the task now; stop working."""
    extended = session.execute(
        update(Task)
        .where(Task.id == task.id, Task.lease_owner == owner, Task.status == "running")
        .values(lease_expires_at=func.now() + timedelta(seconds=lease_seconds))
        .execution_options(synchronize_session=False)
    ).rowcount
    session.commit()
    return extended == 1


def complete(session: Session, task: Task, *, owner: str, output: dict) -> bool:
    """Finish a task. False means the lease was lost, so the caller's work is discarded."""
    finished = session.execute(
        update(Task)
        .where(Task.id == task.id, Task.lease_owner == owner, Task.status == "running")
        .values(status="succeeded", output=output, finished_at=func.now(), lease_expires_at=None)
        .execution_options(synchronize_session=False)
    ).rowcount
    if finished != 1:
        session.rollback()
        return False
    session.commit()
    return True


def backoff_seconds(attempts: int) -> int:
    """30s, 2m, 8m, ... with jitter, so retries of one outage do not arrive together."""
    return int(30 * 4 ** (attempts - 1) * random.uniform(0.8, 1.2))


def fail(session: Session, task: Task, *, owner: str, error: str, retryable: bool = True) -> bool:
    """Schedule another attempt, or bury the task when it is out of attempts."""
    exhausted = not retryable or task.attempts >= task.max_attempts
    values = (
        dict(status="dead", finished_at=func.now())
        if exhausted
        else dict(
            status="pending",
            run_after=func.now() + timedelta(seconds=backoff_seconds(task.attempts)),
        )
    )
    failed = session.execute(
        update(Task)
        .where(Task.id == task.id, Task.lease_owner == owner, Task.status == "running")
        .values(last_error=error[:2000], lease_expires_at=None, **values)
        .execution_options(synchronize_session=False)
    ).rowcount
    if failed != 1:
        session.rollback()
        return False
    session.commit()
    return True
