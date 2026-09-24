"""The daily workflow: for now one stage that collects each enabled discovery source."""

from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.models import Run
from app.orchestration.extract import EXTRACT, extract_handler, plan_extracting
from app.orchestration.investigate import INVESTIGATE, investigate_handler, plan_investigating
from app.orchestration.queue import enqueue
from app.orchestration.workflow import Stage
from app.services.ingestion import collect_source, get_source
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
            input={
                "source": key,
                "country": run.params.get("country", "US"),
                "limit": run.params.get("limit", 10),
            },
            timeout_s=COLLECT_TIMEOUT_S,
        )


DAILY = [
    Stage("collecting", plan_collecting),
    Stage("investigating", plan_investigating),
    Stage("extracting", plan_extracting),
]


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


def build_handlers(client, gateway, model: str) -> dict:
    """What the worker knows how to do."""
    return {
        COLLECT: collect_handler(client),
        INVESTIGATE: investigate_handler(client),
        EXTRACT: extract_handler(gateway, model=model),
    }
