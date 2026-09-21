import asyncio
import os
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import RawItem, Run, Source, Task
from app.orchestration.service import cycle
from app.services.ingestion import seed_sources
from app.sources.catalog import CATALOG
from tests.test_daily import apple_chart


@pytest.fixture
def schema_engine(migrated_database):
    connection, _ = migrated_database
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar()
    engine = create_engine(
        os.environ["TEST_DATABASE_URL"], connect_args={"options": f"-c search_path={schema}"}
    )
    yield engine
    engine.dispose()


def only_app_store(connection):
    with Session(connection) as session:
        seed_sources(session)
        for source in session.scalars(select(Source)):
            source.enabled = source.name == CATALOG["app-store"].name
        session.commit()
    connection.commit()


@pytest.mark.integration
def test_one_cycle_schedules_collects_and_finishes_the_run(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            await cycle(schema_engine, client=client, owner="worker-a", interval_hours=6)

    asyncio.run(go())

    with Session(connection) as session:
        run = session.scalar(select(Run))
        assert run.workflow == "daily"
        assert run.status == "succeeded"
        assert run.stage is None
        assert session.scalar(select(Task.status)) == "succeeded"
        assert session.scalar(select(RawItem.title)) == "Example"


@pytest.mark.integration
def test_a_second_cycle_in_the_same_slot_adds_no_work(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            for _ in range(2):
                await cycle(schema_engine, client=client, owner="worker-a", interval_hours=6)

    asyncio.run(go())

    with Session(connection) as session:
        assert len(list(session.scalars(select(Run)))) == 1
        assert len(list(session.scalars(select(Task)))) == 1


@pytest.mark.integration
def test_cycle_resumes_a_run_left_behind_by_a_dead_worker(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            await cycle(schema_engine, client=client, owner="worker-a", interval_hours=6)

    asyncio.run(go())
    # Simulate the crash: the task never finished and its lease has run out.
    with Session(connection) as session:
        run = session.scalar(select(Run))
        run.status, run.stage, run.finished_at = "running", "collecting", None
        task = session.scalar(select(Task))
        task.status, task.lease_owner = "running", "worker-gone"
        task.lease_expires_at = datetime(2020, 1, 1, tzinfo=UTC)
        session.commit()
    connection.commit()

    asyncio.run(go())

    with Session(connection) as session:
        task = session.scalar(select(Task))
        assert task.status == "succeeded"
        assert task.attempts == 2
        assert session.scalar(select(Run)).status == "succeeded"
        assert len(list(session.scalars(select(RawItem)))) == 1
