from pathlib import Path
p=Path('outputs/opportunity-engine')
def w(n,s):
 f=p/n;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(s.lstrip('\n'))
f=p/'tests/test_database.py';s=f.read_text(); start=s.index('@pytest.fixture');end=s.index('\ndef source',start)
fixture=s[start:end]
w('tests/conftest.py','import os\nimport uuid\nfrom pathlib import Path\n\nimport pytest\nfrom alembic import command\nfrom alembic.config import Config\nfrom sqlalchemy import create_engine, text\n\n'+fixture)
s=s[:start]+s[end:];f.write_text(s)
w('tests/fixtures/hn.json','''
{"id": 123, "type": "story", "title": "Show HN: A &amp; B", "text": "<p>Useful tool</p>", "url": "https://EXAMPLE.com/tool?utm_source=hn", "by": "builder", "score": 14, "descendants": 3, "time": 1789646400}
''')
w('tests/fixtures/feed.xml','''
<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Fixture</title><link>https://example.com</link><description>Offline fixture</description>
<item><guid>story-1</guid><title>A new tool</title><link>https://example.com/tool?utm_source=rss</link><description><![CDATA[<p>Useful tool</p>]]></description><pubDate>Thu, 17 Sep 2026 12:00:00 GMT</pubDate></item>
<item><title>Old</title><link>https://example.com/old</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
<item><title>Unknown date</title><link>https://example.com/unknown</link></item>
<item><title>Bad URL</title><link>javascript:alert(1)</link><pubDate>Thu, 17 Sep 2026 12:00:00 GMT</pubDate></item>
</channel></rss>
''')
w('tests/fixtures/atom.xml','''
<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom fixture</title><id>urn:fixture</id><updated>2026-09-17T12:00:00Z</updated>
<entry><id>urn:story:2</id><title>Atom tool</title><link href="https://example.com/atom"/><updated>2026-09-17T12:00:00Z</updated><content type="html">&lt;p&gt;Atom body&lt;/p&gt;</content></entry></feed>
''')
w('tests/test_collectors.py','''
import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.collectors.base import CollectionContext
from app.collectors.hacker_news import HackerNewsCollector
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url, content_hash, plain_text
from app.collectors.rss import RSSCollector

FIXTURES = Path(__file__).parent / "fixtures"


def context(**changes):
    return CollectionContext(since=datetime(2026, 9, 17, tzinfo=UTC),
                             until=datetime(2026, 9, 18, tzinfo=UTC), **changes)


def run_collector(factory, handler, ctx=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await factory(client).collect(ctx or context())
    return asyncio.run(run())


@pytest.mark.parametrize("value,expected", [
    ("HTTPS://Example.COM:443/a?utm_source=x&b=2&a=1#fragment", "https://example.com/a?b=2&a=1"),
    ("http://example.com:80", "http://example.com/"),
    ("https://example.com/Path/?id=1&id=2&fbclid=bad", "https://example.com/Path/?id=1&id=2"),
    ("http://[::1]:8080/a", "http://[::1]:8080/a"),
])
def test_url_normalization(value, expected):
    assert canonical_url(value) == expected
    assert canonical_url(expected) == expected


@pytest.mark.parametrize("value", ["javascript:alert(1)", "/relative", "https://u:p@host/a"])
def test_bad_urls(value):
    with pytest.raises(ValueError):
        canonical_url(value)


def test_content_hash_and_html():
    assert plain_text("<p>A &amp; B</p><script>bad</script><p>C</p>") == "A & B C"
    assert content_hash("x", "same  body", "https://a.com") == content_hash(
        "y", "same body", "https://b.com")
    assert content_hash("x", "", "https://a.com") != content_hash("x", "", "https://b.com")


def test_context_validation():
    with pytest.raises(ValidationError):
        context(max_results=201)
    with pytest.raises(ValidationError):
        CollectionContext(since=datetime(2026, 1, 2), until=datetime(2026, 1, 1))


def test_hn_normalization_and_deduped_requests():
    calls = []
    item = json.loads((FIXTURES / "hn.json").read_text())
    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=item if "/item/" in request.url.path else [123, 123])
    result = run_collector(HackerNewsCollector, handler)
    assert len(result.items) == 1
    assert result.items[0].title == "Show HN: A & B"
    assert result.items[0].url == "https://example.com/tool"
    assert result.items[0].metadata["comments"] == 3
    assert calls.count("/v0/item/123.json") == 1


def test_hn_skips_deleted_old_and_counts_failed_items():
    def handler(request):
        if "/item/" not in request.url.path:
            return httpx.Response(200, json=[1, 2, 3, 4])
        ident = int(request.url.path.split("/")[-1].split(".")[0])
        responses = {1: {"deleted": True}, 2: {"type": "story", "time": 1},
                     3: {"type": "story"}, 4: None}
        return httpx.Response(200, json=responses[ident])
    result = run_collector(HackerNewsCollector, handler)
    assert not result.items
    assert result.skipped == 3
    assert result.errors == 1


def test_hn_request_budget():
    calls = []
    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=None if "/item/" in request.url.path else list(range(1, 99)))
    run_collector(HackerNewsCollector, handler, context(max_results=2, queries=["ask"]))
    assert len(calls) == 7  # one listing, at most 3 * max_results item requests


@pytest.mark.parametrize("file,count,skipped,errors", [("feed.xml", 1, 2, 1), ("atom.xml", 1, 0, 0)])
def test_feeds(file, count, skipped, errors):
    result = run_collector(lambda client: RSSCollector(client, "https://example.com/feed"),
                           lambda request: httpx.Response(200, content=(FIXTURES / file).read_bytes()))
    assert len(result.items) == count
    assert result.skipped == skipped
    assert result.errors == errors
    assert result.items[0].content in {"Useful tool", "Atom body"}


def test_invalid_feed_fails():
    with pytest.raises(FetchError):
        run_collector(lambda client: RSSCollector(client, "https://example.com/feed"),
                      lambda request: httpx.Response(200, text="not a feed"))


def test_retry_and_size_limit():
    async def run():
        calls = 0
        def handler(request):
            nonlocal calls
            calls += 1
            return httpx.Response(503 if calls < 3 else 200, content=b"12345")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await fetch(client, "https://example.com") == b"12345"
            assert calls == 3
            with pytest.raises(FetchError, match="size limit"):
                await fetch(client, "https://example.com", max_bytes=3)
    asyncio.run(run())
''')
w('tests/test_ingestion.py','''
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

pytestmark = pytest.mark.integration


def test_feed_to_raw_and_repeat_run(migrated_database):
    connection, _ = migrated_database
    async def run():
        with Session(connection) as session:
            seed_sources(session)
            seed_sources(session)
            assert session.scalar(select(func.count()).select_from(Source)) == 4
            feed = (Path(__file__).parent / "fixtures/atom.xml").read_bytes()
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, content=feed)
            )) as client:
                context = CollectionContext(since=datetime(2026, 9, 17, tzinfo=UTC),
                                            until=datetime(2026, 9, 18, tzinfo=UTC))
                first = await collect_source(session, client, "verge", context)
                second = await collect_source(session, client, "verge", context)
                assert first.inserted == 1
                assert second.inserted == 0 and second.duplicates == 1
                item = session.scalar(select(RawItem))
                assert item.content == "Atom body"
                assert item.processing_status == "pending"
                assert get_source(session, "verge").last_checked_at is not None
                source = get_source(session, "verge")
                source.enabled = False
                session.commit()
                assert (await collect_source(session, client, "verge", context)).disabled
    asyncio.run(run())


def test_duplicates_do_not_abort_batch(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        src = get_source(session, "hn")
        items = [CollectedItem(external_id=str(i), url=f"https://example.com/{i}",
                               title=f"Title {i}", content=body,
                               published_at=datetime.now(UTC))
                 for i, body in enumerate(["same body", "same body", "different body"])]
        result = persist_result(session, src, CollectionResult(items=items))
        assert result.inserted == 2 and result.duplicates == 1
        assert session.scalar(select(func.count()).select_from(RawItem)) == 2
''')
