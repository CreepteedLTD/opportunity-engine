import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors.attention import CATEGORIES, AttentionCollector
from app.collectors.base import CollectionContext
from app.collectors.http import FetchError
from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import RawItem, SourceSnapshot
from app.services.ingestion import get_source, persist_result, seed_sources


def context():
    return CollectionContext(
        since=datetime(2026, 9, 1, tzinfo=UTC), until=datetime.now(UTC), max_results=2
    )


def apple(ids):
    return {
        "feed": {
            "updated": {"label": "test"},
            "entry": [
                {
                    "im:name": {"label": f"App {i}"},
                    "im:artist": {"label": "Maker"},
                    "summary": {"label": f"Invoices &amp; receipts for app {i}"},
                    "id": {
                        "label": f"https://apps.apple.com/us/app/id{i}?uo=2",
                        "attributes": {"im:id": i},
                    },
                }
                for i in ids
            ],
        }
    }


def collect(key, payload):
    async def run():
        requests = []

        def handler(request):
            requests.append(request)
            return (
                httpx.Response(200, content=payload)
                if isinstance(payload, bytes)
                else httpx.Response(200, json=payload)
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await AttentionCollector(client, key).collect(context())
            assert len(requests) == (len(CATEGORIES) if key == "app-store" else 1)
            return result

    return asyncio.run(run())


def test_apple_category_revenue_ranks_with_descriptions():
    result = collect("app-store", apple(["1", "2", "3"]))
    assert [e["rank"] for e in result.snapshot["entries"]] == [1, 2] * len(CATEGORIES)
    assert len(result.items) == 2 * len(CATEGORIES)
    assert result.snapshot["surface"] == "category-top-grossing"
    first = result.items[0]
    assert first.content == (
        "App 1 by Maker is #1 by revenue among Business apps in the US App Store.\n"
        "Invoices & receipts for app 1"
    )
    assert first.url == "https://apps.apple.com/us/app/id1"


def test_google_unique_query_links_and_no_rank():
    xml = b"""<rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
    <item><title>one</title><link>https://trends.google.com/trending/rss</link>
    <pubDate>Fri, 18 Sep 2026 07:30:00 -0700</pubDate>
    <ht:approx_traffic>500+</ht:approx_traffic></item>
    <item><title>two</title><link>https://trends.google.com/trending/rss</link>
    <pubDate>Fri, 18 Sep 2026 07:30:00 -0700</pubDate></item>
    </channel></rss>"""
    result = collect("google-trends", xml)
    assert len({i.url for i in result.items}) == 2
    assert result.snapshot["entries"][0]["traffic"] == "500+"
    assert all(e["rank"] is None for e in result.snapshot["entries"])


def test_bad_response_and_country_validation():
    with pytest.raises(FetchError):
        collect("google-trends", b"<html></html>")
    with pytest.raises(FetchError):
        collect("app-store", {"feed": {"entry": "nope"}})
    with pytest.raises(ValueError):
        CollectionContext(**{**context().model_dump(), "country": "../us"})


@pytest.mark.integration
def test_snapshots_survive_deduplication_and_compare_only_same_scope(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        source = get_source(session, "app-store")
        first = collect("app-store", apple(["1", "2"]))
        first.snapshot["captured_at"] = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        persist_result(session, source, first)
        second = collect("app-store", apple(["2", "1"]))
        outcome = persist_result(session, source, second)
        assert outcome.duplicates == 2 * len(CATEGORIES)
        assert session.scalar(select(func.count()).select_from(RawItem)) == 2
        assert session.scalar(select(func.count()).select_from(SourceSnapshot)) == 2
        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        with TestClient(app) as client:
            history = client.get("/api/snapshots").json()
            assert history[0]["entries"][0]["rank_change"] == 1
            assert history[1]["previous_at"] is None
            third = collect("app-store", apple(["3", "2"]))
            third.snapshot["country"] = "GB"
            persist_result(session, source, third)
            history = client.get("/api/snapshots").json()
            assert history[0]["previous_at"] is None
