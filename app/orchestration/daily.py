"""The daily workflow: for now one stage that collects each enabled discovery source."""

import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.models import Run
from app.orchestration.check import CHECK, check_handler, plan_checking
from app.orchestration.extract import EXTRACT, extract_handler, plan_extracting
from app.orchestration.generate import GENERATE, generate_handler, plan_generating
from app.orchestration.investigate import INVESTIGATE, investigate_handler, plan_investigating
from app.orchestration.queue import enqueue
from app.orchestration.research import (
    ANSWER,
    PLAN,
    answer_handler,
    plan_handler,
    plan_researching,
)
from app.orchestration.workflow import Stage
from app.services.ingestion import collect_source, get_source
from app.sources.catalog import implemented_discovery_keys

COLLECT = "collect_source"
COLLECT_TIMEOUT_S = 45
WINDOW_HOURS = 48


def plan_collecting(session: Session, run: Run) -> None:
    for key in implemented_discovery_keys(run.params.get("profile", "general")):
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
    Stage("generating", plan_generating),
    Stage("checking", plan_checking),
    Stage("researching", plan_researching),
]
RESEARCH = [Stage("researching", plan_researching)]
CHECKING = [Stage("checking", plan_checking)]


def bound_search(search_gateway, session: Session, task):
    """Searches made while collecting count against the run budget and are cached per run."""
    if search_gateway is None:
        return None
    run = session.get(Run, task.run_id)
    source = task.input["source"]

    async def search(query: str, freshness: str):
        digest = hashlib.sha256(query.encode()).hexdigest()[:16]
        return await search_gateway.search(
            session,
            run=run,
            step_key=f"search:{run.key}:{source}:{digest}",
            query=query,
            purpose=f"collect:{source}"[:50],
            count=10,
            freshness=freshness,
            task_id=task.id,
        )

    return search


def collect_handler(client, search_gateway=None):
    """Bind the HTTP client the worker shares between tasks."""

    async def handle(session: Session, task) -> dict:
        now = datetime.now(UTC)
        context = CollectionContext(
            since=now - timedelta(hours=WINDOW_HOURS),
            until=now,
            country=task.input.get("country", "US"),
            max_results=task.input.get("limit", 10),
        )
        summary = await collect_source(
            session,
            client,
            task.input["source"],
            context,
            search=bound_search(search_gateway, session, task),
        )
        return summary.model_dump()

    return handle


def build_handlers(
    client,
    gateway,
    model: str,
    generate: tuple | None = None,
    search=None,
    research: tuple | None = None,
) -> dict:
    """What the worker knows how to do. Each purpose uses the extract route unless given one."""
    generate_gateway, generate_model = generate or (gateway, model)
    research_gateway, research_model = research or (gateway, model)
    return {
        COLLECT: collect_handler(client, search),
        INVESTIGATE: investigate_handler(client),
        EXTRACT: extract_handler(gateway, model=model),
        GENERATE: generate_handler(generate_gateway, model=generate_model),
        PLAN: plan_handler(research_gateway, model=research_model),
        ANSWER: answer_handler(research_gateway, model=research_model, search_gateway=search),
        CHECK: check_handler(research_gateway, model=research_model, search_gateway=search),
    }
