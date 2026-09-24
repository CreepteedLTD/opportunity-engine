import asyncio
import os
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.llm.gateway import Gateway
from app.models import RawItem, Run, Source, Task
from app.orchestration.daily import build_handlers
from app.orchestration.queue import start_run
from app.orchestration.service import cycle
from app.services.ingestion import seed_sources
from app.sources.catalog import CATALOG
from tests.test_daily import apple_chart
from tests.test_extraction import FOUND, NOTHING
from tests.test_llm import FakeProvider, reply

PARAMS = {"country": "US", "limit": 10, "extract_limit": 25, "investigate_limit": 5}


def handlers_for(client, *replies):
    gateway = Gateway(FakeProvider(*replies))
    return build_handlers(client, gateway, "fake/model")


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
            await cycle(
                schema_engine,
                handlers=handlers_for(client, reply(FOUND), reply(NOTHING)),
                owner="worker-a",
                interval_hours=6,
                params=PARAMS,
                budget_usd=0.25,
            )

    asyncio.run(go())

    with Session(connection) as session:
        run = session.scalar(select(Run))
        assert run.workflow == "daily"
        assert run.status == "succeeded"
        assert run.stage is None
        assert sorted(set(session.scalars(select(Task.kind)))) == [
            "collect_source",
            "extract_item",
            "investigate_entity",
        ]
        titles = sorted(session.scalars(select(RawItem.title)))
        # The chart entry, plus the richer detail record the investigate stage fetched.
        assert titles == ["Example", "Example — App Store details"]


@pytest.mark.integration
def test_a_second_cycle_in_the_same_slot_adds_no_work(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            for _ in range(2):
                await cycle(
                    schema_engine,
                    handlers=handlers_for(client, reply(NOTHING), reply(NOTHING)),
                    owner="worker-a",
                    interval_hours=6,
                    params=PARAMS,
                    budget_usd=0.25,
                )

    asyncio.run(go())

    with Session(connection) as session:
        assert len(list(session.scalars(select(Run)))) == 1
        assert len(list(session.scalars(select(Task)))) == 4  # collect, investigate, 2 extracts


@pytest.mark.integration
def test_cycle_resumes_a_run_left_behind_by_a_dead_worker(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            await cycle(
                schema_engine,
                handlers=handlers_for(client, *[reply(NOTHING)] * 4),
                owner="worker-a",
                interval_hours=6,
                params=PARAMS,
                budget_usd=0.25,
            )

    asyncio.run(go())
    # Simulate the crash: the task never finished and its lease has run out.
    with Session(connection) as session:
        run = session.scalar(select(Run))
        run.status, run.stage, run.finished_at = "running", "collecting", None
        task = session.scalar(select(Task).where(Task.kind == "collect_source"))
        task.status, task.lease_owner = "running", "worker-gone"
        task.lease_expires_at = datetime(2020, 1, 1, tzinfo=UTC)
        session.commit()
    connection.commit()

    asyncio.run(go())

    with Session(connection) as session:
        task = session.scalar(select(Task).where(Task.kind == "collect_source"))
        assert task.status == "succeeded"
        assert task.attempts == 2
        assert session.scalar(select(Run)).status == "succeeded"
        assert len(list(session.scalars(select(RawItem)))) == 2


@pytest.mark.integration
def test_runs_of_unknown_workflows_do_not_stall_the_worker(migrated_database, schema_engine):
    connection, _ = migrated_database
    only_app_store(connection)
    with Session(connection) as session:
        # An eval run is stored like any other run, but the worker does not drive it.
        start_run(session, workflow="eval", key="eval:v1:some-model")
        session.commit()
    connection.commit()

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            await cycle(
                schema_engine,
                handlers=handlers_for(client, *[reply(NOTHING)] * 4),
                owner="worker-a",
                interval_hours=6,
                params=PARAMS,
                budget_usd=0.25,
            )

    asyncio.run(go())

    with Session(connection) as session:
        daily = session.scalar(select(Run).where(Run.workflow == "daily"))
        assert daily.status == "succeeded"
