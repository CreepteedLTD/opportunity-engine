import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.registry import build_collector
from app.collectors.search import PRODUCT_HUNT_QUERIES
from app.search.provider import SearchResult
from app.services.ingestion import get_source, seed_sources
from app.sources.catalog import implemented_discovery_keys

NOW = datetime(2026, 11, 9, tzinfo=UTC)


def review(url, text):
    return SearchResult(
        title="HeyGen reviews", url=url, snippet=text, published=None, extra_snippets=()
    )


def test_product_hunt_reads_reviews_and_comments_through_search():
    asked = []

    async def search(query, freshness):
        asked.append((query, freshness))
        return [
            review("https://www.producthunt.com/products/heygen/reviews", "Plan too expensive"),
            review("https://example.com/heygen", "Not Product Hunt"),
        ]

    collector = build_collector("product-hunt", None, search)
    result = asyncio.run(
        collector.collect(CollectionContext(since=NOW - timedelta(days=2), until=NOW))
    )
    assert [q for q, _ in asked] == PRODUCT_HUNT_QUERIES
    assert {f for _, f in asked} == {"pm"}
    assert [i.url for i in result.items] == ["https://www.producthunt.com/products/heygen/reviews"]
    assert result.items[0].content == "Plan too expensive"
    assert result.items[0].metadata["signal"] == "product_feedback_candidate"
    assert "product-hunt" in implemented_discovery_keys()


def test_product_hunt_collects_nothing_without_search():
    result = asyncio.run(
        build_collector("product-hunt", None).collect(
            CollectionContext(since=NOW - timedelta(days=2), until=NOW)
        )
    )
    assert result.items == [] and result.skipped == len(PRODUCT_HUNT_QUERIES)


@pytest.mark.integration
def test_product_hunt_is_seeded_as_a_search_source(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        assert get_source(session, "product-hunt").collection_method == "search"
