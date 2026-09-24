import asyncio

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import RawItem, Source, Task
from app.orchestration.investigate import INVESTIGATE, investigate_handler, plan_investigating
from app.orchestration.queue import claim, complete, start_run
from app.services.ingestion import get_source, seed_sources
from app.sources.catalog import CATALOG

DETAILS = {
    "resultCount": 1,
    "results": [
        {
            "trackId": 123,
            "trackName": "Momo: AI Photo & Video Maker",
            "description": "Turn a selfie into a short film. Weekly subscription after a trial.",
            "trackViewUrl": "https://apps.apple.com/us/app/id123",
            "formattedPrice": "Free",
            "averageUserRating": 4.6,
            "userRatingCount": 18432,
            "genres": ["Photo & Video", "Entertainment"],
            "releaseDate": "2025-02-01T00:00:00Z",
            "currentVersionReleaseDate": "2026-09-18T00:00:00Z",
            "sellerName": "Momo Labs",
            "version": "3.1.0",
        }
    ],
}


def lookup(request):
    assert request.url.host == "itunes.apple.com"
    assert request.url.params["id"] == "123"
    return httpx.Response(200, json=DETAILS)


def empty(request):
    return httpx.Response(200, json={"resultCount": 0, "results": []})


def chart_item(session, *, app_id="123", title="Momo: AI Photo & Video Maker"):
    source = get_source(session, "app-store")
    item = RawItem(
        source_id=source.id,
        external_id=f"US:{app_id}",
        title=title,
        content=f"{title} · US overall-top-free: rank 4.",
        url=f"https://apps.apple.com/us/app/id{app_id}",
        content_hash=app_id.rjust(64, "0"),
        metadata_={"country": "US", "surface": "overall-top-free"},
    )
    session.add(item)
    session.flush()
    return item


def a_run(session, key="daily:investigate", limit=5):
    run = start_run(session, workflow="daily", key=key, stage="investigating")
    run.params = {"country": "US", "investigate_limit": limit}
    session.commit()
    return run


def investigate(session, handler_transport=lookup):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler_transport)) as client:
            handler = investigate_handler(client)
            task = claim(session, owner="worker-a")
            output = await handler(session, task)
            complete(session, task, owner="worker-a", output=output)
            return output

    return asyncio.run(go())


@pytest.mark.integration
def test_stage_queues_chart_apps_within_the_limit(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session, limit=2)
        for app_id in ("1", "2", "3"):
            chart_item(session, app_id=app_id, title=f"App {app_id}")
        session.commit()

        plan_investigating(session, run)
        session.commit()

        keys = sorted(session.scalars(select(Task.key)))
        assert keys == ["investigate:app:US:1", "investigate:app:US:2"]
        assert session.scalar(select(Task.kind)) == INVESTIGATE


@pytest.mark.integration
def test_investigation_saves_the_app_details_as_new_evidence(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session)
        chart_item(session)
        session.commit()
        plan_investigating(session, run)
        session.commit()

        output = investigate(session)

        assert output == {"details": 1}
        saved = session.scalar(select(RawItem).where(RawItem.external_id == "app-details:US:123"))
        assert "Turn a selfie into a short film" in saved.content
        assert "18432 ratings" in saved.content
        assert "Updated 2026-09-18" in saved.content
        assert saved.metadata_["app_id"] == "123"
        assert saved.metadata_["rating_count"] == 18432
        assert saved.url != "https://apps.apple.com/us/app/id123"  # the chart item keeps that URL


@pytest.mark.integration
def test_an_app_is_investigated_once(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session)
        chart_item(session)
        session.commit()
        plan_investigating(session, run)
        session.commit()
        investigate(session)

        later = a_run(session, key="daily:investigate-again")
        plan_investigating(session, later)
        session.commit()

        assert session.scalar(select(Task).where(Task.run_id == later.id)) is None


@pytest.mark.integration
def test_an_app_with_no_details_is_recorded_honestly(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session)
        chart_item(session)
        session.commit()
        plan_investigating(session, run)
        session.commit()

        output = investigate(session, handler_transport=empty)

        assert output == {"details": 0}
        assert (
            session.scalar(select(RawItem).where(RawItem.external_id == "app-details:US:123"))
            is None
        )


@pytest.mark.integration
def test_other_sources_are_left_alone(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session)
        trends = session.scalar(select(Source).where(Source.name == CATALOG["google-trends"].name))
        session.add(
            RawItem(
                source_id=trends.id,
                external_id="US:abc",
                title="xbox",
                content="xbox · US trending search.",
                url="https://trends.google.com/trends/explore?geo=US&q=xbox",
                content_hash="a" * 64,
            )
        )
        session.commit()

        plan_investigating(session, run)
        session.commit()

        assert session.scalar(select(Task)) is None
