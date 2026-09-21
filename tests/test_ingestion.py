import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.jobs.collect import collect_source
from app.models import RawItem, Source
from app.services.ingestion import get_source, persist_result, seed_sources
from app.sources.catalog import CATALOG

pytestmark = pytest.mark.integration


def test_feed_to_raw_and_repeat_run(migrated_database):
    connection, _ = migrated_database

    async def run():
        with Session(connection) as session:
            seed_sources(session)
            seed_sources(session)
            assert session.scalar(select(func.count()).select_from(Source)) == len(CATALOG)
            feed = (Path(__file__).parent / "fixtures/atom.xml").read_bytes()
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request: httpx.Response(200, content=feed))
            ) as client:
                context = CollectionContext(
                    since=datetime(2026, 9, 17, tzinfo=UTC), until=datetime(2026, 9, 18, tzinfo=UTC)
                )
                first = await collect_source(
                    session,
                    client,
                    "verge",
                    context,
                    research_context="Fixture opportunity research",
                )
                second = await collect_source(
                    session,
                    client,
                    "verge",
                    context,
                    research_context="Fixture opportunity research",
                )
                assert first.inserted == 1
                assert second.inserted == 0 and second.duplicates == 1
                item = session.scalar(select(RawItem))
                assert item.content == "Atom body"
                assert item.processing_status == "pending"
                assert get_source(session, "verge").last_checked_at is not None
                source = get_source(session, "verge")
                source.enabled = False
                session.commit()
                assert (
                    await collect_source(
                        session,
                        client,
                        "verge",
                        context,
                        research_context="Fixture opportunity research",
                    )
                ).disabled

    asyncio.run(run())


def test_duplicates_do_not_abort_batch(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        src = get_source(session, "hn")
        items = [
            CollectedItem(
                external_id=str(i),
                url=f"https://example.com/{i}",
                title=f"Title {i}",
                content=body,
                published_at=datetime.now(UTC),
            )
            for i, body in enumerate(["same body", "same body", "different body"])
        ]
        result = persist_result(session, src, CollectionResult(items=items))
        assert result.inserted == 2 and result.duplicates == 1
        assert session.scalar(select(func.count()).select_from(RawItem)) == 2


def test_hn_to_raw_and_failed_fetch_preserves_last_checked(migrated_database):
    import json

    from app.collectors.http import FetchError

    connection, _ = migrated_database

    async def run():
        with Session(connection) as session:
            seed_sources(session)
            item = json.loads((Path(__file__).parent / "fixtures/hn.json").read_text())
            context = CollectionContext(
                since=datetime(2026, 9, 17, tzinfo=UTC),
                until=datetime(2026, 9, 18, tzinfo=UTC),
            )
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200, json=item if "/item/" in request.url.path else [123]
                    )
                )
            ) as client:
                assert (
                    await collect_source(
                        session,
                        client,
                        "hn",
                        context,
                        research_context="Fixture opportunity research",
                    )
                ).inserted == 1
            persisted = session.scalar(select(RawItem))
            assert persisted.metadata_["score"] == 14
            previous = get_source(session, "hn").last_checked_at
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request: httpx.Response(403))
            ) as client:
                with pytest.raises(FetchError):
                    await collect_source(
                        session,
                        client,
                        "hn",
                        context,
                        research_context="Fixture opportunity research",
                    )
            assert get_source(session, "hn").last_checked_at == previous
            assert session.scalar(select(func.count()).select_from(RawItem)) == 1

    asyncio.run(run())


@pytest.mark.parametrize("key", ["openai", "google-ai", "deepmind", "github-releases"])
def test_new_sources_persist_and_deduplicate(migrated_database, key):
    import json

    connection, _ = migrated_database

    async def run():
        with Session(connection) as session:
            seed_sources(session)
            src = get_source(session, key)
            src.enabled = False
            session.commit()
            seed_sources(session)
            session.refresh(src)
            assert not src.enabled  # reseeding preserves user choices
            src.enabled = True
            session.commit()
            fixture = Path(__file__).parent / "fixtures"

            def handler(request):
                if key == "github-releases":
                    release = json.loads((fixture / "releases.json").read_text())[0]
                    return httpx.Response(200, json=[release])
                return httpx.Response(200, content=(fixture / "atom.xml").read_bytes())

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                context = CollectionContext(
                    since=datetime(2026, 9, 17, tzinfo=UTC), until=datetime(2026, 9, 18, tzinfo=UTC)
                )
                first = await collect_source(
                    session, client, key, context, research_context="Fixture opportunity research"
                )
                second = await collect_source(
                    session, client, key, context, research_context="Fixture opportunity research"
                )
            # Same fixture from multiple repositories still deduplicates by global URL/hash.
            assert first.inserted == 1 and second.inserted == 0
            assert second.duplicates >= 1
            saved = session.scalar(select(RawItem))
            assert saved.source_id == src.id
            assert saved.processing_status == "pending"
            assert get_source(session, key).last_checked_at is not None

    asyncio.run(run())
