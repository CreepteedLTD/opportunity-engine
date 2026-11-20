import asyncio
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.llm.gateway import BudgetExceeded
from app.models import WebSearch
from app.orchestration.queue import start_run
from app.search.gateway import SearchGateway, search_gateway_for
from app.search.provider import BraveSearch, SearchError, SearchResult

BRAVE_BODY = {
    "web": {
        "results": [
            {
                "title": "Indie founder hits $12k MRR",
                "url": "https://example.com/story",
                "description": "He grew it to $12k MRR in eight months.",
                "page_age": "2026-09-01T00:00:00Z",
            },
            {"title": "Second", "url": "https://example.com/2", "description": "More"},
        ]
    }
}


class FakeSearch:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.queries = []

    async def search(self, query, *, count=5, freshness=None):
        self.queries.append((query, count, freshness))
        return self.pages.pop(0)


def results(n=2):
    return [
        SearchResult(title=f"T{i}", url=f"https://example.com/{i}", snippet="s", published=None)
        for i in range(n)
    ]


def a_run(session, key, budget="1.00"):
    run = start_run(session, workflow="daily", key=key)
    run.budget_usd = Decimal(budget)
    session.commit()
    return run


def look_up(gateway, session, run, query="founder revenue", step_key="search:1"):
    return asyncio.run(
        gateway.search(session, run=run, step_key=step_key, query=query, purpose="research")
    )


def test_brave_results_are_parsed():
    def handler(request):
        assert request.url.params["q"] == "founder revenue"
        assert request.headers["X-Subscription-Token"] == "test-key"
        return httpx.Response(200, json=BRAVE_BODY)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = BraveSearch(client, api_key="test-key")
            return await provider.search("founder revenue", count=2)

    found = asyncio.run(go())

    assert [r.url for r in found] == ["https://example.com/story", "https://example.com/2"]
    assert found[0].snippet == "He grew it to $12k MRR in eight months."
    assert found[0].published == "2026-09-01T00:00:00Z"
    assert found[1].published is None


def test_a_failing_search_is_reported_without_the_key():
    def handler(request):
        return httpx.Response(401, text="bad token test-key")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await BraveSearch(client, api_key="test-key").search("anything")

    with pytest.raises(SearchError) as failure:
        asyncio.run(go())
    assert "test-key" not in str(failure.value)


@pytest.mark.integration
def test_a_search_is_recorded_with_its_cost(migrated_database):
    connection, _ = migrated_database
    provider = FakeSearch(results(2))
    with Session(connection) as session:
        run = a_run(session, "daily:search")

        found = look_up(SearchGateway(provider, price_per_1000=5.0), session, run)

        assert len(found) == 2
        recorded = session.scalar(select(WebSearch))
        assert recorded.query == "founder revenue"
        assert recorded.purpose == "research"
        assert recorded.status == "succeeded"
        assert float(recorded.cost_usd) == pytest.approx(0.005)
        assert float(session.scalar(select(type(run).spent_usd))) == pytest.approx(0.005)


@pytest.mark.integration
def test_the_same_search_is_not_paid_for_twice(migrated_database):
    connection, _ = migrated_database
    provider = FakeSearch(results(2))
    with Session(connection) as session:
        run = a_run(session, "daily:cached")
        gateway = SearchGateway(provider, price_per_1000=5.0)

        first = look_up(gateway, session, run)
        second = look_up(gateway, session, run)

        assert [r.url for r in first] == [r.url for r in second]
        assert len(provider.queries) == 1


@pytest.mark.integration
def test_searching_stops_when_the_run_is_out_of_budget(migrated_database):
    connection, _ = migrated_database
    provider = FakeSearch(results(2))
    with Session(connection) as session:
        run = a_run(session, "daily:broke", budget="0.00")

        with pytest.raises(BudgetExceeded):
            look_up(SearchGateway(provider, price_per_1000=5.0), session, run)

        assert provider.queries == []
        assert session.scalar(select(WebSearch)) is None


@pytest.mark.integration
def test_a_provider_failure_is_recorded_and_raised(migrated_database):
    connection, _ = migrated_database

    class Broken:
        async def search(self, query, *, count=5, freshness=None):
            raise SearchError("HTTPStatusError")

    with Session(connection) as session:
        run = a_run(session, "daily:broken")

        with pytest.raises(SearchError):
            look_up(SearchGateway(Broken(), price_per_1000=5.0), session, run)

        recorded = session.scalar(select(WebSearch))
        assert recorded.status == "failed"
        assert recorded.error == "HTTPStatusError"


def test_search_is_off_until_a_provider_and_key_are_configured():
    async def build(**settings):
        async with httpx.AsyncClient() as client:
            return search_gateway_for(Settings(_env_file=None, **settings), client)

    assert asyncio.run(build()) is None
    assert asyncio.run(build(search_provider="brave")) is None  # no key yet
    gateway = asyncio.run(
        build(search_provider="brave", brave_api_key="k", search_price_per_1000=5.0)
    )
    assert isinstance(gateway.provider, BraveSearch)
    assert gateway.price == Decimal("0.005")


@pytest.mark.integration
def test_a_failed_search_can_be_retried_under_the_same_key(migrated_database):
    connection, _ = migrated_database

    class Flaky:
        def __init__(self):
            self.calls = 0

        async def search(self, query, *, count=5, freshness=None):
            self.calls += 1
            if self.calls == 1:
                raise SearchError("timeout")
            return results(2)

    provider = Flaky()
    with Session(connection) as session:
        run = a_run(session, "daily:flaky")
        gateway = SearchGateway(provider, price_per_1000=5.0)
        with pytest.raises(SearchError):
            look_up(gateway, session, run)
        assert len(look_up(gateway, session, run)) == 2
        [row] = session.scalars(select(WebSearch)).all()
        assert row.status == "succeeded" and row.error is None
