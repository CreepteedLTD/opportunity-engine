from datetime import UTC, datetime

import pytest
from sqlalchemy.orm import Session

from app.orchestration.queue import claim, complete, enqueue, fail, start_run
from app.orchestration.workflow import Stage, advance, schedule_run

STAGES = [
    Stage("one", lambda session, run: enqueue(session, run, kind="noop", key="one:1", input={})),
    Stage("two", lambda session, run: enqueue(session, run, kind="noop", key="two:1", input={})),
]


def begin(session, key):
    run = start_run(session, workflow="test", key=key, stage="one")
    STAGES[0].plan(session, run)
    session.commit()
    return run


def finish_current_task(session, *, outcome="succeeded"):
    task = claim(session, owner="worker-a")
    if outcome == "succeeded":
        complete(session, task, owner="worker-a", output={})
    else:
        fail(session, task, owner="worker-a", error="boom", retryable=False)


@pytest.mark.integration
def test_stage_holds_while_a_task_is_unfinished(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = begin(session, "test:holds")

        advance(session, run, STAGES)

        assert run.stage == "one"
        assert run.status == "running"


@pytest.mark.integration
def test_finished_stage_plans_the_next_one(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = begin(session, "test:next")
        finish_current_task(session)

        advance(session, run, STAGES)

        assert run.stage == "two"
        assert claim(session, owner="worker-b").key == "two:1"


@pytest.mark.integration
def test_run_succeeds_after_the_last_stage(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = begin(session, "test:done")
        finish_current_task(session)
        advance(session, run, STAGES)
        finish_current_task(session)

        advance(session, run, STAGES)

        assert run.stage is None
        assert run.status == "succeeded"
        assert run.finished_at is not None


@pytest.mark.integration
def test_run_is_partial_when_a_task_died(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = begin(session, "test:partial")
        finish_current_task(session, outcome="dead")
        advance(session, run, STAGES)
        finish_current_task(session)

        advance(session, run, STAGES)

        assert run.status == "partial"


@pytest.mark.integration
def test_advancing_twice_changes_nothing(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = begin(session, "test:twice")
        finish_current_task(session)

        advance(session, run, STAGES)
        advance(session, run, STAGES)

        assert run.stage == "two"
        finish_current_task(session)
        advance(session, run, STAGES)
        assert run.status == "succeeded"
        assert run.finished_at <= datetime.now(UTC)


@pytest.mark.integration
def test_one_run_per_schedule_slot(migrated_database):
    connection, _ = migrated_database
    now = datetime(2026, 9, 21, 13, 40, tzinfo=UTC)
    with Session(connection) as session:
        created = schedule_run(session, workflow="test", stages=STAGES, interval_hours=6, now=now)
        again = schedule_run(session, workflow="test", stages=STAGES, interval_hours=6, now=now)

        assert created.key == "test:2026-09-21T12:00Z"
        assert created.stage == "one"
        assert again is None


@pytest.mark.integration
def test_the_next_slot_starts_a_new_run(migrated_database):
    connection, _ = migrated_database
    now = datetime(2026, 9, 21, 13, 40, tzinfo=UTC)
    later = datetime(2026, 9, 21, 18, 5, tzinfo=UTC)
    with Session(connection) as session:
        first = schedule_run(session, workflow="test", stages=STAGES, interval_hours=6, now=now)
        second = schedule_run(session, workflow="test", stages=STAGES, interval_hours=6, now=later)

        assert second is not None
        assert second.key != first.key
