import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.orm import Session

from app.api.collection import CollectRequest
from app.collectors.base import CollectionContext
from app.collectors.registry import build_collector
from app.services.ingestion import get_source, persist_result, seed_sources
from app.sources.catalog import implemented_discovery_keys

FEED = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Products</title>
<entry><id>tag:example:1</id><title>A small product</title>
<published>2026-01-01T00:00:00Z</published><updated>2026-09-18T00:00:00Z</updated>
<link href="https://www.producthunt.com/products/example?utm_source=feed"/>
<content type="html">&lt;p&gt;Useful description&lt;/p&gt;
&lt;script&gt;bad()&lt;/script&gt;</content></entry>
<entry><id>tag:example:2</id><title>Old</title><updated>2026-01-01T00:00:00Z</updated>
<link href="https://www.producthunt.com/products/old"/></entry></feed>"""


def collect():
    async def run():
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200, content=FEED)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            collector = build_collector("product-hunt", client)
            result = await collector.collect(
                CollectionContext(
                    since=datetime(2026, 9, 17, tzinfo=UTC), until=datetime(2026, 9, 19, tzinfo=UTC)
                )
            )
        assert len(requests) == 1
        assert str(requests[0].url) == "https://www.producthunt.com/feed"
        return result

    return asyncio.run(run())


def test_recent_listing_preserves_original_date_and_does_not_follow_links():
    result = collect()
    assert len(result.items) == 1 and result.skipped == 1
    item = result.items[0]
    assert item.content == "Useful description"
    assert item.url == "https://www.producthunt.com/products/example"
    assert item.metadata["feed_published"].startswith("2026-01-01")
    assert item.metadata["feed_updated"].startswith("2026-09-18")
    assert item.metadata["signal"] == "product_listing"
    assert "product-hunt" in implemented_discovery_keys()
    assert CollectRequest().sources == implemented_discovery_keys()


@pytest.mark.integration
def test_product_hunt_repeated_ingestion_deduplicates(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        source = get_source(session, "product-hunt")
        assert source.collection_method == "rss"
        first = persist_result(session, source, collect())
        second = persist_result(session, source, collect())
        assert first.inserted == 1 and second.duplicates == 1
