import asyncio
import os

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Run, Task
from app.orchestration.queue import claim, enqueue, start_run
from app.orchestration.worker import execute_one


@pytest.fixture
def schema_engine(migrated_database):
    connection, _ = migrated_database
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar()
    engine = create_engine(
        os.environ["TEST_DATABASE_URL"], connect_args={"options": f"-c search_path={schema}"}
    )
    yield engine
    engine.dispose()


def queue_task(connection, *, key, timeout_s=45, kind="noop"):
    with Session(connection) as session:
        run = start_run(session, workflow="test", key=f"run:{key}", stage="one")
        enqueue(session, run, kind=kind, key=key, input={}, timeout_s=timeout_s)
        session.commit()
    connection.commit()


def stored(connection, key):
    with Session(connection) as session:
        return session.scalar(select(Task).where(Task.key == key))


@pytest.mark.integration
def test_worker_stores_the_handler_result(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="ok")

    async def handler(session, task):
        return {"inserted": 2}

    asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={"noop": handler}))

    task = stored(connection, "ok")
    assert task.status == "succeeded"
    assert task.output == {"inserted": 2}


@pytest.mark.integration
def test_worker_schedules_a_retry_when_the_handler_raises(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="boom")

    async def handler(session, task):
        raise RuntimeError("upstream refused the connection")

    asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={"noop": handler}))

    task = stored(connection, "boom")
    assert task.status == "pending"
    assert "RuntimeError" in task.last_error


@pytest.mark.integration
def test_worker_abandons_a_task_that_runs_past_its_timeout(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="slow", timeout_s=1)
    started = asyncio.Event()

    async def handler(session, task):
        started.set()
        await asyncio.sleep(30)

    asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={"noop": handler}))

    task = stored(connection, "slow")
    assert task.status == "pending"
    assert "timeout" in task.last_error.lower()


@pytest.mark.integration
def test_handler_writes_are_discarded_when_the_lease_is_lost(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="fenced")

    async def handler(session, task):
        session.add(Run(workflow="written-by-handler", key="run:written", stage=None, params={}))
        session.flush()
        with Session(schema_engine) as thief:
            stolen = thief.scalar(select(Task).where(Task.key == "fenced"))
            stolen.lease_owner = "worker-b"
            thief.commit()
        return {"inserted": 1}

    asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={"noop": handler}))

    with Session(connection) as session:
        assert session.scalar(select(Run).where(Run.key == "run:written")) is None
    task = stored(connection, "fenced")
    assert task.status == "running"
    assert task.output is None


@pytest.mark.integration
def test_worker_reports_nothing_to_do_on_an_empty_queue(migrated_database, schema_engine):
    connection, _ = migrated_database

    async def handler(session, task):
        raise AssertionError("must not run")

    assert (
        asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={"noop": handler}))
        is None
    )


@pytest.mark.integration
def test_unknown_task_kind_dies_without_retrying(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="mystery", kind="not-registered")

    asyncio.run(execute_one(schema_engine, owner="worker-a", handlers={}))

    task = stored(connection, "mystery")
    assert task.status == "dead"
    assert task.attempts == 1


@pytest.mark.integration
def test_lease_is_renewed_while_the_handler_works(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="long", timeout_s=5)

    async def handler(session, task):
        await asyncio.sleep(1.2)
        return {}

    asyncio.run(
        execute_one(
            schema_engine,
            owner="worker-a",
            handlers={"noop": handler},
            lease_seconds=1,
            heartbeat_seconds=0.4,
        )
    )

    task = stored(connection, "long")
    assert task.status == "succeeded"
    assert task.attempts == 1


@pytest.mark.integration
def test_claim_prefers_the_task_that_has_waited_longest(migrated_database, schema_engine):
    connection, _ = migrated_database
    queue_task(connection, key="first")
    queue_task(connection, key="second")

    with Session(connection) as session:
        assert claim(session, owner="worker-a").key == "first"
