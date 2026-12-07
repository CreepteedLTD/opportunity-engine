"""Searches go through the run budget and are stored, so a repeat costs nothing."""

import logging
import time
import uuid
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.llm.gateway import BudgetExceeded
from app.models import Run, WebSearch
from app.search.provider import BraveSearch, SearchError, SearchResult

logger = logging.getLogger(__name__)


class SearchGateway:
    def __init__(self, provider, *, price_per_1000: float = 0.0):
        self.provider = provider
        self.price = Decimal(str(price_per_1000)) / 1000

    async def search(
        self,
        session: Session,
        *,
        run: Run,
        step_key: str,
        query: str,
        purpose: str,
        count: int = 5,
        freshness: str | None = None,
        task_id=None,
    ) -> list[SearchResult]:
        cached = session.scalar(
            select(WebSearch).where(WebSearch.step_key == step_key, WebSearch.status == "succeeded")
        )
        if cached is not None:
            return [SearchResult(**entry) for entry in cached.results]

        self._reserve(session, run)
        started = time.monotonic()
        try:
            found = await self.provider.search(query, count=count, freshness=freshness)
        except SearchError as failure:
            self._record(
                session,
                run,
                task_id,
                step_key,
                query,
                purpose,
                [],
                started,
                status="failed",
                error=str(failure),
            )
            raise
        self._record(
            session, run, task_id, step_key, query, purpose, found, started, status="succeeded"
        )
        return found

    def _reserve(self, session: Session, run: Run) -> None:
        held = session.execute(
            update(Run)
            .where(Run.id == run.id, Run.spent_usd + self.price <= Run.budget_usd)
            .values(spent_usd=Run.spent_usd + self.price)
            .execution_options(synchronize_session=False)
        ).rowcount
        session.commit()
        if held != 1:
            raise BudgetExceeded(f"run {run.key} cannot afford another search")

    def _record(
        self, session, run, task_id, step_key, query, purpose, found, started, *, status, error=None
    ) -> None:
        values = dict(
            run_id=run.id,
            task_id=task_id,
            step_key=step_key,
            provider=type(self.provider).__name__,
            query=query,
            purpose=purpose,
            results=[result.__dict__ for result in found],
            cost_usd=self.price,
            latency_ms=int((time.monotonic() - started) * 1000),
            status=status,
            error=error,
        )
        session.execute(
            pg_insert(WebSearch)
            .values(id=uuid.uuid4(), **values)
            .on_conflict_do_update(index_elements=[WebSearch.step_key], set_=values)
        )
        session.commit()


def search_gateway_for(settings, client) -> "SearchGateway | None":
    """None means this deployment has no search; callers must cope without it."""
    if settings.search_provider != "brave" or settings.brave_api_key is None:
        return None
    provider = BraveSearch(client, api_key=settings.brave_api_key.get_secret_value())
    return SearchGateway(provider, price_per_1000=settings.search_price_per_1000)
