"""The daily workflow: for now one stage that collects each enabled discovery source."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.jobs.collect import collect_source
from app.models import Run
from app.orchestration.queue import enqueue
from app.orchestration.workflow import Stage
from app.services.ingestion import get_source
from app.sources.catalog import implemented_discovery_keys

COLLECT = "collect_source"
COLLECT_TIMEOUT_S = 45
WINDOW_HOURS = 48


def plan_collecting(session: Session, run: Run) -> None:
    for key in implemented_discovery_keys():
        if not get_source(session, key).enabled:
            continue
        enqueue(
            session,
            run,
            kind=COLLECT,
            key=f"collect:{run.key}:{key}",
            input={"source": key, **run.params},
            timeout_s=COLLECT_TIMEOUT_S,
        )


DAILY = [Stage("collecting", plan_collecting)]


def collect_handler(client):
    """Bind the HTTP client the worker shares between tasks."""

    async def handle(session: Session, task) -> dict:
        now = datetime.now(UTC)
        context = CollectionContext(
            since=now - timedelta(hours=WINDOW_HOURS),
            until=now,
            country=task.input.get("country", "US"),
            max_results=task.input.get("limit", 10),
        )
        summary = await collect_source(session, client, task.input["source"], context)
        return summary.model_dump()

    return handle
