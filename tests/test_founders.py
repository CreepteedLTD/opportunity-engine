import asyncio
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.founders import FounderStoriesCollector
from app.collectors.http import FetchError
from app.services.ingestion import get_source, persist_result, seed_sources

PAGE = b"""<html><a href="/post/no">Generic developer post</a>
<div class="featured"><div class="story">
<a class="story__text-link" href="/post/real?utm_source=home">
<h3 class="story__title">A $5k MRR <em>business</em></h3>
<p class="story__summary">Founder reports revenue.<script>bad()</script></p></a></div>
<div><a class="story__text-link" href="/post/real"><h3 class="story__title">Duplicate $5k</h3>
<p class="story__summary">Revenue story</p></a></div>
<div><a class="story__text-link" href="https://other.example/post/x">
<h3 class="story__title">$5k</h3>
<p class="story__summary">External</p></a></div></div>
<div><a class="story__text-link" href="/post/outside"><h3 class="story__title">$9k</h3>
<p class="story__summary">Outside featured</p></a></div></html>"""


def collect(payload=PAGE):
    async def run():
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, content=payload)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await FounderStoriesCollector(client).collect(
                CollectionContext(since=datetime(2026, 9, 1, tzinfo=UTC), until=datetime.now(UTC))
            )
            assert len(calls) == 1
            return result

    return asyncio.run(run())


def test_bounded_featured_listing_not_verified_revenue():
    result = collect()
    assert len(result.items) == 1 and result.errors == 1 and result.skipped == 1
    item = result.items[0]
    assert item.url == "https://www.indiehackers.com/post/real"
    assert "bad()" not in item.content
    assert not item.metadata["revenue_verified"]
    assert item.metadata["source_published_at"] is None


def test_changed_layout_fails_visibly():
    with pytest.raises(FetchError):
        collect(b"<html><h1>Sign in</h1></html>")


@pytest.mark.integration
def test_founder_evidence_repeat_ingestion(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        source = get_source(session, "founder-stories")
        assert persist_result(session, source, collect()).inserted == 1
        assert persist_result(session, source, collect()).duplicates == 1
