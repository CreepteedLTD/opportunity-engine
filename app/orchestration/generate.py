"""Turn new observations into opportunities, or into more evidence for existing ones."""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.llm.gateway import BudgetExceeded
from app.models import LlmCall, Observation, Opportunity, OpportunityObservation, Run, Task
from app.orchestration.extract import load_prompt
from app.orchestration.queue import enqueue

logger = logging.getLogger(__name__)

GENERATE = "generate_opportunities"
GENERATE_TIMEOUT_S = 180
PROMPT_VERSION = "opportunity_generator_v2"
DEFAULT_LIMIT = 30
EARLIER_LIMIT = 20
EARLIER_DAYS = 14
EXISTING_LIMIT = 50
EXISTING_DAYS = 60

OpportunityType = Literal[
    "saas",
    "consumer_app",
    "mobile_app",
    "website",
    "lead_generation",
    "automation_service",
    "content",
    "browser_extension",
    "data_product",
    "developer_tool",
    "ai_service",
    "marketplace",
    "local_business",
    "arbitrage",
    "localization",
    "experiment",
    "other",
]


ObservationRef = Annotated[str, Field(pattern=r"^[NE][0-9]+$")]
OpportunityRef = Annotated[str, Field(pattern=r"^P[0-9]+$")]


class OpportunityDraft(BaseModel):
    title: str
    summary: str
    opportunity_type: OpportunityType
    target_user: str
    problem_or_behavior: str
    proposed_mechanism: str
    why_now: str
    distribution_hypothesis: str
    monetization_hypothesis: str
    time_to_test: str
    observation_refs: list[ObservationRef] = Field(min_length=1, max_length=8)


class Supporting(BaseModel):
    opportunity_ref: OpportunityRef
    observation_refs: list[ObservationRef] = Field(min_length=1, max_length=8)


class Generation(BaseModel):
    opportunities: list[OpportunityDraft] = Field(default_factory=list, max_length=3)
    supporting: list[Supporting] = Field(default_factory=list, max_length=10)


def plan_generating(session: Session, run: Run) -> None:
    """One task per run, with its inputs fixed now so a retry sees the same batch."""
    params = run.params or {}
    limit = params.get("generate_limit", DEFAULT_LIMIT)
    if not limit:
        return
    new = list(
        session.scalars(
            select(Observation.id)
            .where(Observation.considered_at.is_(None))
            .order_by(Observation.observed_at.desc())
            .limit(limit)
        )
    )
    if not new:
        return
    now = datetime.now(UTC)
    earlier = session.scalars(
        select(Observation.id)
        .where(
            Observation.considered_at.is_not(None),
            Observation.observed_at >= now - timedelta(days=EARLIER_DAYS),
        )
        .order_by(
            (Observation.commercial_signal_score + Observation.change_score).desc(),
            Observation.observed_at.desc(),
        )
        .limit(EARLIER_LIMIT)
    )
    existing = session.scalars(
        select(Opportunity.id)
        .where(Opportunity.created_at >= now - timedelta(days=EXISTING_DAYS))
        .order_by(Opportunity.created_at.desc())
        .limit(EXISTING_LIMIT)
    )
    enqueue(
        session,
        run,
        kind=GENERATE,
        key=f"generate:{run.key}",
        input={
            "new": [str(i) for i in new],
            "earlier": [str(i) for i in earlier],
            "existing": [str(i) for i in existing],
        },
        timeout_s=GENERATE_TIMEOUT_S,
    )


def describe_observation(label: str, obs: Observation) -> str:
    return (
        f"{label} [{obs.observation_type}] {obs.title}\n"
        f"   {obs.summary}\n"
        f'   Evidence: "{obs.evidence_quote}" ({obs.source_url})'
    )


def describe_opportunity(label: str, opp: Opportunity) -> str:
    return f"{label} [{opp.status}] {opp.title} — {opp.summary}"


def messages_for(new, earlier, existing, *, prompt_version: str = PROMPT_VERSION) -> list[dict]:
    parts = ["NEW observations:"]
    parts += [describe_observation(label, obs) for label, obs in new.items()]
    if earlier:
        parts += ["", "EARLIER observations:"]
        parts += [describe_observation(label, obs) for label, obs in earlier.items()]
    if existing:
        parts += ["", "EXISTING opportunities:"]
        parts += [describe_opportunity(label, opp) for label, opp in existing.items()]
    return [
        {"role": "system", "content": load_prompt(prompt_version)},
        {"role": "user", "content": "\n".join(parts)},
    ]


def labelled(session: Session, model, ids: list[str], prefix: str) -> dict:
    rows = {row.id: row for row in session.scalars(select(model).where(model.id.in_(ids)))}
    found = [rows[uuid.UUID(i)] for i in ids if uuid.UUID(i) in rows]
    return {f"{prefix}{n}": row for n, row in enumerate(found, start=1)}


def link(session: Session, opportunity_id, observation_ids, call_id) -> int:
    if not observation_ids:
        return 0
    rows = [
        {"opportunity_id": opportunity_id, "observation_id": obs_id, "llm_call_id": call_id}
        for obs_id in observation_ids
    ]
    result = session.execute(
        insert(OpportunityObservation)
        .values(rows)
        .on_conflict_do_nothing()
        .returning(OpportunityObservation.observation_id)
    )
    return len(result.all())


def generate_handler(gateway, *, model: str):
    """Bind the gateway and the routed model the worker uses for this purpose."""

    async def handle(session: Session, task: Task) -> dict:
        run = session.get(Run, task.run_id)
        version = (run.params or {}).get("generator_prompt_version", PROMPT_VERSION)
        new = labelled(session, Observation, task.input["new"], "N")
        earlier = labelled(session, Observation, task.input["earlier"], "E")
        existing = labelled(session, Opportunity, task.input["existing"], "P")
        if not new:
            return {"opportunities": 0, "linked": 0, "unsupported": 0}
        try:
            generation = await gateway.complete(
                session,
                run=run,
                step_key=f"{task.key}:call",
                purpose="generate",
                prompt_version=version,
                messages=messages_for(new, earlier, existing, prompt_version=version),
                schema=Generation,
                model=model,
                task_id=task.id,
            )
        except BudgetExceeded:
            logger.warning("Budget exhausted run=%s; observations wait for the next run", run.key)
            return {"opportunities": 0, "skipped": "budget_exhausted"}

        call_id = session.scalar(select(LlmCall.id).where(LlmCall.step_key == f"{task.key}:call"))
        observations = {**new, **earlier}
        created = linked = unsupported = 0
        for draft in generation.opportunities:
            refs = [observations[r].id for r in draft.observation_refs if r in observations]
            if not any(r in new for r in draft.observation_refs):
                unsupported += 1
                continue
            fields = draft.model_dump(exclude={"observation_refs"})
            opportunity = Opportunity(prompt_version=version, llm_call_id=call_id, **fields)
            session.add(opportunity)
            session.flush()
            link(session, opportunity.id, list(dict.fromkeys(refs)), call_id)
            created += 1
        for support in generation.supporting:
            target = existing.get(support.opportunity_ref)
            refs = [observations[r].id for r in support.observation_refs if r in observations]
            if target is None or not refs:
                continue
            linked += link(session, target.id, list(dict.fromkeys(refs)), call_id)

        session.execute(
            update(Observation)
            .where(Observation.id.in_([obs.id for obs in new.values()]))
            .values(considered_at=func.now())
            .execution_options(synchronize_session=False)
        )
        return {"opportunities": created, "linked": linked, "unsupported": unsupported}

    return handle
