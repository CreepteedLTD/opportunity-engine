import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.search import market_changes, reddit
from app.llm.gateway import BudgetExceeded
from app.models import RawItem, Task, WebSearch
from app.orchestration.daily import COLLECT, collect_handler
from app.orchestration.queue import enqueue
from app.search.gateway import SearchGateway
from app.search.provider import SearchError, SearchResult
from app.services.ingestion import seed_sources
from tests.test_search import FakeSearch, a_run

NOW = datetime(2026, 11, 9, 12, tzinfo=UTC)


def context(**overrides):
    return CollectionContext(since=NOW - timedelta(days=2), until=NOW, **overrides)


def thread(n, host="www.reddit.com", **fields):
    return SearchResult(
        title=fields.get("title", f"r/SaaS on Reddit: Thread {n}"),
        url=f"https://{host}/r/SaaS/comments/{n}/x/",
        snippet=fields.get("snippet", "I spend hours on invoices &amp; reminders"),
        published=fields.get("published", "2026-11-05T10:00:00"),
        extra_snippets=fields.get("extra", ()),
    )


def searching(*pages):
    asked = []

    async def search(query, freshness):
        asked.append((query, freshness))
        page = pages[len(asked) - 1] if len(asked) <= len(pages) else []
        if isinstance(page, Exception):
            raise page
        return page

    return search, asked


def test_reddit_keeps_reddit_threads_with_their_excerpts():
    search, asked = searching(
        [
            thread(
                1,
                extra=(
                    "I'd pay <strong>$20</strong> a month",
                    "I spend hours on invoices & reminders",
                ),
            ),
            thread(1),
            thread(2, host="example.com"),
        ]
    )

    result = asyncio.run(reddit(search).collect(context(queries=["q"])))

    assert asked == [("q", "pm")]
    [item] = result.items
    assert item.content == "I spend hours on invoices & reminders\nI'd pay $20 a month"
    assert item.published_at == datetime(2026, 11, 5, 10, tzinfo=UTC)
    assert item.metadata["hunter"] == "Weirdness"
    assert item.metadata["query"] == "q"
    assert result.skipped == 2


def test_missing_dates_fall_back_to_the_window_end_and_the_cap_holds():
    search, _ = searching([thread(n, published=None) for n in range(5)])

    result = asyncio.run(market_changes(search).collect(context(queries=["q"], max_results=3)))

    assert len(result.items) == 3
    assert {i.published_at for i in result.items} == {NOW}
    assert result.items[0].metadata["hunter"] == "Change"


def test_a_failed_search_is_counted_and_the_rest_still_run():
    search, asked = searching(SearchError("HTTPStatusError"), BudgetExceeded("spent"), [thread(1)])

    result = asyncio.run(reddit(search).collect(context(queries=["a", "b", "c"])))

    assert len(asked) == 3
    assert result.errors == 2
    assert len(result.items) == 1


def test_without_search_nothing_is_collected():
    result = asyncio.run(reddit(None).collect(context()))
    assert result.items == []
    assert result.skipped == 5


@pytest.mark.integration
def test_collect_task_searches_through_the_run_budget(migrated_database):
    connection, _ = migrated_database
    provider = FakeSearch(*[[thread(n, snippet=f"pain number {n}")] for n in range(5)])
    with Session(connection) as session:
        seed_sources(session)
        run = a_run(session, "daily:reddit")
        enqueue(session, run, kind=COLLECT, key="collect:reddit", input={"source": "reddit"})
        task = session.scalar(select(Task).where(Task.key == "collect:reddit"))
        handle = collect_handler(None, SearchGateway(provider, price_per_1000=5.0))

        summary = asyncio.run(handle(session, task))

        assert summary["inserted"] == 5
        assert len(provider.queries) == 5
        assert {q[2] for q in provider.queries} == {"pm"}
        searches = session.scalars(select(WebSearch)).all()
        assert {s.purpose for s in searches} == {"collect:reddit"}
        assert all(s.step_key.startswith("search:daily:reddit:reddit:") for s in searches)
        assert float(session.get(type(run), run.id).spent_usd) == pytest.approx(0.025)
        assert session.scalar(select(RawItem.url).limit(1)).startswith("https://www.reddit.com/")
