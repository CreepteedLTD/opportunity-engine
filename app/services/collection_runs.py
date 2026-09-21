"""Tracked manual execution. Dedicated connection keeps the global lock across commits."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.models import CollectionRun
from app.services.ingestion import IngestionSummary
from app.sources.catalog import CATALOG

LOCK_ID = 714209613


class CollectionBusy(Exception):
    pass


def run_view(run):
    return dict(
        id=str(run.id),
        started_at=run.started_at.isoformat(),
        finished_at=run.finished_at.isoformat() if run.finished_at else None,
        status=run.status,
        trigger=run.trigger,
        parameters=run.parameters,
        results=run.results,
    )


async def execute_run(
    connection,
    keys,
    context,
    *,
    trigger="ui",
    research_context=None,
    client=None,
    interval_hours=None,
):
    from app.jobs.collect import collect_source

    locked = connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_ID})
    connection.commit()
    if not locked:
        raise CollectionBusy()
    try:
        with Session(connection, expire_on_commit=False) as session:
            if interval_hours is not None:
                last = session.scalar(
                    select(func.max(CollectionRun.started_at)).where(
                        CollectionRun.trigger == "scheduled"
                    )
                )
                if last is not None and datetime.now(UTC) < last + timedelta(hours=interval_hours):
                    return None
            # Owning the exclusive lock proves no tracked worker remains for old running rows.
            session.execute(
                update(CollectionRun)
                .where(CollectionRun.status == "running")
                .values(status="interrupted", finished_at=datetime.now(UTC))
            )
            run = CollectionRun(
                started_at=datetime.now(UTC),
                status="running",
                trigger=trigger,
                parameters={
                    "sources": list(keys),
                    "country": context.country.upper(),
                    "limit": context.max_results,
                    "since": context.since.isoformat(),
                    "until": context.until.isoformat(),
                    "research_context": research_context,
                },
                results=[],
            )
            session.add(run)
            session.commit()

            async def collect_all(http_client):
                for key in keys:
                    try:
                        summary = await asyncio.wait_for(
                            collect_source(
                                session,
                                http_client,
                                key,
                                context,
                                research_context=research_context,
                            ),
                            timeout=45,
                        )
                    except Exception as exc:
                        session.rollback()
                        logging.getLogger(__name__).warning(
                            "Collection failed source=%s error_type=%s", key, type(exc).__name__
                        )
                        summary = IngestionSummary(
                            source=CATALOG[key].name,
                            errors=1,
                            reason="timeout"
                            if isinstance(exc, TimeoutError)
                            else "collection_failed",
                        )
                    run.results = [*run.results, {"key": key, **summary.model_dump()}]
                    session.commit()

            try:
                if client is not None:
                    await collect_all(client)
                else:
                    async with httpx.AsyncClient(
                        timeout=10, max_redirects=5, headers={"User-Agent": "OpportunityEngine/0.1"}
                    ) as http_client:
                        await collect_all(http_client)
                errors = any(r["errors"] for r in run.results)
                success = any(
                    r["fetched"] > 0 or (not r["errors"] and not r["disabled"] and not r["reason"])
                    for r in run.results
                )
                run.status = (
                    ("partial" if success else "failed")
                    if errors
                    else ("completed" if success else "skipped")
                )
                run.finished_at = datetime.now(UTC)
                session.commit()
                return run_view(run)
            except BaseException:
                session.rollback()
                run.status = "interrupted"
                run.finished_at = datetime.now(UTC)
                session.commit()
                raise
    finally:
        connection.rollback()
        connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_ID})
        connection.commit()
