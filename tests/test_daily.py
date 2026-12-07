import asyncio
import os

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import RawItem, Source, Task
from app.orchestration.daily import DAILY, collect_handler
from app.orchestration.queue import start_run
from app.orchestration.worker import execute_one
from app.services.ingestion import seed_sources
from app.sources.catalog import CATALOG, implemented_discovery_keys


@pytest.fixture
def schema_engine(migrated_database):
    connection, _ = migrated_database
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar()
    engine = create_engine(
        os.environ["TEST_DATABASE_URL"], connect_args={"options": f"-c search_path={schema}"}
    )
    yield engine
    engine.dispose()


def apple_chart(request):
    """The Apple chart feed, plus the lookup the investigate stage makes for each app."""
    if request.url.host == "itunes.apple.com" and "/rss/" not in request.url.path:
        return httpx.Response(
            200,
            json={
                "resultCount": 1,
                "results": [
                    {
                        "trackName": "Example",
                        "description": "An example app with a weekly subscription.",
                        "trackViewUrl": "https://apps.apple.com/us/app/id123",
                        "formattedPrice": "Free",
                        "averageUserRating": 4.2,
                        "userRatingCount": 900,
                        "genres": ["Utilities"],
                        "releaseDate": "2025-01-01T00:00:00Z",
                        "currentVersionReleaseDate": "2026-09-10T00:00:00Z",
                        "sellerName": "Example Ltd",
                        "version": "1.2",
                    }
                ],
            },
        )
    if request.url.host != "itunes.apple.com":
        return httpx.Response(404)
    return httpx.Response(
        200,
        json={
            "feed": {
                "entry": [
                    {
                        "im:name": {"label": "Example"},
                        "id": {
                            "label": "https://apps.apple.com/us/app/id123",
                            "attributes": {"im:id": "123"},
                        },
                    }
                ],
            }
        },
    )


@pytest.mark.integration
def test_collecting_stage_skips_paused_sources(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        paused = CATALOG[implemented_discovery_keys()[0]].name
        session.scalar(select(Source).where(Source.name == paused)).enabled = False
        session.commit()
        run = start_run(session, workflow="daily", key="daily:paused", stage="collecting")
        run.params = {"country": "US", "limit": 10}

        DAILY[0].plan(session, run)
        session.commit()

        queued = list(session.scalars(select(Task.input).where(Task.run_id == run.id)))
        sources = [entry["source"] for entry in queued]
        assert sources == implemented_discovery_keys()[1:]
        assert queued[0] == {"source": sources[0], "country": "US", "limit": 10}


@pytest.mark.integration
def test_collect_task_saves_evidence_and_reports_counts(migrated_database, schema_engine):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = start_run(session, workflow="daily", key="daily:collect", stage="collecting")
        run.params = {"country": "US", "limit": 10}
        session.commit()
        for source in session.scalars(select(Source)):
            source.enabled = source.name == CATALOG["app-store"].name
        session.commit()
        DAILY[0].plan(session, run)
        session.commit()
    connection.commit()

    async def collect():
        async with httpx.AsyncClient(transport=httpx.MockTransport(apple_chart)) as client:
            await execute_one(
                schema_engine,
                owner="worker-a",
                handlers={"collect_source": collect_handler(client)},
            )

    asyncio.run(collect())

    with Session(connection) as session:
        task = session.scalar(select(Task).where(Task.run_id.is_not(None)))
        assert task.status == "succeeded"
        assert task.output["inserted"] == 1
        assert session.scalar(select(RawItem.title)) == "Example"
