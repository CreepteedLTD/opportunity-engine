import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.orchestration.queue import claim, complete, enqueue, fail, heartbeat, start_run


def worker_session(connection, statement_timeout_ms: int = 5000):
    """A session on its own connection, in the same test schema."""
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar()
    options = f"-c search_path={schema} -c statement_timeout={statement_timeout_ms}"
    engine = create_engine(os.environ["TEST_DATABASE_URL"], connect_args={"options": options})
    return Session(engine), engine


@pytest.mark.integration
def test_claim_marks_task_running_and_counts_the_attempt(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:2026-09-21T12:00Z")
        enqueue(session, run, kind="collect_source", key="collect:google-trends", input={})
        session.commit()

        task = claim(session, owner="worker-a")

        assert task.status == "running"
        assert task.attempts == 1
        assert task.lease_owner == "worker-a"
        assert task.lease_expires_at > datetime.now(UTC)


@pytest.mark.integration
def test_two_workers_claim_different_tasks_without_waiting(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:race")
        for name in ("a", "b"):
            enqueue(session, run, kind="collect_source", key=f"collect:{name}", input={})
        session.commit()
    connection.commit()

    # Claims overlap: worker-a holds its transaction open while worker-b claims.
    # A short statement timeout turns "waited for the other worker" into a failure.
    first, first_engine = worker_session(connection, statement_timeout_ms=2000)
    second, second_engine = worker_session(connection, statement_timeout_ms=2000)
    try:
        claimed_first = claim(first, owner="worker-a")
        claimed_second = claim(second, owner="worker-b")
        assert claimed_first is not None and claimed_second is not None
        assert claimed_first.id != claimed_second.id
    finally:
        first.close()
        second.close()
        first_engine.dispose()
        second_engine.dispose()


@pytest.mark.integration
def test_expired_lease_is_reclaimed_and_the_attempt_is_counted(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:lease")
        enqueue(session, run, kind="collect_source", key="collect:lease", input={})
        session.commit()
        abandoned = claim(session, owner="worker-a")
        abandoned.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()

        reclaimed = claim(session, owner="worker-b")

        assert reclaimed is not None
        assert reclaimed.id == abandoned.id
        assert reclaimed.lease_owner == "worker-b"
        assert reclaimed.attempts == 2


@pytest.mark.integration
def test_heartbeat_extends_the_lease_of_the_owner(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:beat")
        enqueue(session, run, kind="collect_source", key="collect:beat", input={})
        session.commit()
        task = claim(session, owner="worker-a", lease_seconds=30)
        first_lease = task.lease_expires_at

        assert heartbeat(session, task, owner="worker-a", lease_seconds=120) is True
        session.refresh(task)
        assert task.lease_expires_at > first_lease


@pytest.mark.integration
def test_heartbeat_reports_loss_when_another_worker_took_over(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:stolen")
        enqueue(session, run, kind="collect_source", key="collect:stolen", input={})
        session.commit()
        task = claim(session, owner="worker-a")
        task.lease_owner = "worker-b"
        session.commit()

        assert heartbeat(session, task, owner="worker-a") is False


@pytest.mark.integration
def test_complete_stores_the_output_and_marks_the_task_succeeded(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:done")
        enqueue(session, run, kind="collect_source", key="collect:done", input={})
        session.commit()
        task = claim(session, owner="worker-a")

        assert complete(session, task, owner="worker-a", output={"inserted": 3}) is True
        session.refresh(task)
        assert task.status == "succeeded"
        assert task.output == {"inserted": 3}
        assert task.finished_at is not None


@pytest.mark.integration
def test_complete_is_refused_after_another_worker_took_the_task(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:fenced")
        enqueue(session, run, kind="collect_source", key="collect:fenced", input={})
        session.commit()
        task = claim(session, owner="worker-a")
        task.lease_owner = "worker-b"
        session.commit()

        assert complete(session, task, owner="worker-a", output={"inserted": 3}) is False
        session.refresh(task)
        assert task.status == "running"
        assert task.output is None


@pytest.mark.integration
def test_failed_task_waits_for_backoff_before_it_runs_again(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:retry")
        enqueue(session, run, kind="collect_source", key="collect:retry", input={})
        session.commit()
        task = claim(session, owner="worker-a")

        fail(session, task, owner="worker-a", error="connection reset")

        session.refresh(task)
        assert task.status == "pending"
        assert task.last_error == "connection reset"
        assert task.run_after > datetime.now(UTC)
        assert claim(session, owner="worker-b") is None


@pytest.mark.integration
def test_task_dies_when_the_attempt_limit_is_reached(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:dead")
        enqueue(session, run, kind="collect_source", key="collect:dead", input={}, max_attempts=2)
        session.commit()
        for _ in range(2):
            task = claim(session, owner="worker-a")
            fail(session, task, owner="worker-a", error="boom")
            task.run_after = datetime.now(UTC)  # skip the backoff wait
            session.commit()

        session.refresh(task)
        assert task.status == "dead"
        assert task.finished_at is not None


@pytest.mark.integration
def test_permanent_failure_skips_the_remaining_attempts(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_run(session, workflow="daily", key="daily:permanent")
        enqueue(session, run, kind="collect_source", key="collect:permanent", input={})
        session.commit()
        task = claim(session, owner="worker-a")

        fail(session, task, owner="worker-a", error="404 not found", retryable=False)

        session.refresh(task)
        assert task.status == "dead"
        assert task.attempts == 1
