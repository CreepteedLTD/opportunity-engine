import asyncio
from datetime import UTC, datetime
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.collection import CollectRequest
from app.collectors.base import CollectionContext
from app.config import Settings
from app.main import create_app
from app.models import CollectionRun
from app.services.collection_runs import LOCK_ID, CollectionBusy, execute_run
from app.services.ingestion import seed_sources


def test_controls_reject_research_planned_duplicates_and_invalid_bounds():
    for body in [
        {"sources": ["hn"]},
        {"sources": ["youtube"]},
        {"sources": ["app-store"] * 2},
        {"limit": 51},
        {"limit": True},
        {"country": "../"},
        {"limit": 0},
    ]:
        with pytest.raises(ValueError):
            CollectRequest(**body)
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert client.post("/api/collection-runs", json={}).status_code == 403


def test_collection_busy():
    connection = MagicMock()
    connection.scalar.return_value = False
    with pytest.raises(CollectionBusy):
        asyncio.run(execute_run(connection, [], None))


@pytest.mark.integration
def test_tracked_partial_run_and_interrupted_recovery(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        session.add(
            CollectionRun(
                started_at=datetime.now(UTC),
                status="running",
                trigger="ui",
                parameters={},
                results=[],
            )
        )
        session.commit()
    context = CollectionContext(since=datetime(2026, 9, 1, tzinfo=UTC), until=datetime.now(UTC))

    async def run():
        def handler(request):
            if request.url.host == "trends.google.com":
                return httpx.Response(403)
            return httpx.Response(
                200,
                json={
                    "feed": {
                        "country": "us",
                        "results": [
                            {
                                "id": "123",
                                "name": "Example",
                                "url": "https://apps.apple.com/us/app/id123",
                            }
                        ],
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await execute_run(
                connection, ["google-trends", "app-store"], context, client=client
            )
            assert result["status"] == "partial"
            assert result["results"][0]["reason"] == "collection_failed"
            assert result["results"][1]["inserted"] == 1
            assert "403" not in str(result["results"])
            skipped = await execute_run(connection, ["youtube"], context, client=client)
            assert skipped["status"] == "skipped"

    asyncio.run(run())
    with Session(connection) as session:
        states = list(session.scalars(select(CollectionRun.status)))
        assert set(states) == {"interrupted", "partial", "skipped"}
    # No session advisory lock is left on the retained connection.
    held = connection.scalar(
        text(
            "SELECT count(*) FROM pg_locks WHERE locktype='advisory' "
            "AND pid=pg_backend_pid() AND objid=:key"
        ),
        {"key": LOCK_ID},
    )
    assert held == 0


@pytest.mark.integration
def test_database_lock_rejects_second_connection(migrated_database):
    connection, _ = migrated_database
    connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_ID})
    connection.commit()
    try:
        with connection.engine.connect() as other:
            with pytest.raises(CollectionBusy):
                asyncio.run(execute_run(other, [], None))
    finally:
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_ID})
        connection.commit()


@pytest.mark.integration
def test_scheduled_cadence_survives_restarts_and_does_not_replay(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
    context = CollectionContext(since=datetime(2026, 9, 1, tzinfo=UTC), until=datetime.now(UTC))

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(403))
        ) as client:
            first = await execute_run(
                connection,
                ["google-trends"],
                context,
                trigger="scheduled",
                interval_hours=6,
                client=client,
            )
            assert first["status"] == "failed"
            second = await execute_run(
                connection,
                ["google-trends"],
                context,
                trigger="scheduled",
                interval_hours=6,
                client=client,
            )
            assert second is None
            with Session(connection) as session:
                old = session.get(CollectionRun, first["id"])
                from datetime import timedelta

                old.started_at -= timedelta(hours=7)
                session.commit()
            third = await execute_run(
                connection,
                ["google-trends"],
                context,
                trigger="scheduled",
                interval_hours=6,
                client=client,
            )
            assert third is not None and third["id"] != first["id"]

    asyncio.run(run())
