"""The weekly shortlist: what deserves attention from the last seven days, read live.

No model call and no stored report: it is ranked from the user's decisions and from
how many independent sources back each idea, so it is never stale and costs nothing.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.opportunities import CheckNote, backing, note_of
from app.database import get_session
from app.models import (
    LlmCall,
    Observation,
    Opportunity,
    OpportunityCheck,
    OpportunityFeedback,
    OpportunityObservation,
    RawItem,
    ResearchQuestion,
    Source,
    WebSearch,
)

router = APIRouter(prefix="/api/shortlist", tags=["shortlist"])
DB = Annotated[Session, Depends(get_session)]

STRONGEST = 5
EXPERIMENTS = 3
UNUSED = 5
OPEN = ("candidate", "promising", "researching", "validating", "build")
LIKED = ("promising", "researching", "validating", "build")
EXPERIMENT_TYPES = ("experiment", "content", "arbitrage", "other")
CONFIDENCE_RANK = {None: 0, "low": 0, "medium": 1, "high": 2}


class Pick(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    opportunity_type: str
    summary: str
    why_now: str
    target_user: str
    monetization_hypothesis: str
    time_to_test: str
    sources: int
    observations: int
    biggest_unknown: str
    check: CheckNote | None = None


class ScreenedOut(BaseModel):
    id: uuid.UUID
    title: str
    reason: str
    decided_at: datetime


class Strengthened(BaseModel):
    id: uuid.UUID
    title: str
    status: str
    new_observations: int


class Unused(BaseModel):
    title: str
    summary: str
    evidence_quote: str | None
    source: str
    source_url: str


class Decided(BaseModel):
    id: uuid.UUID
    title: str
    verdict: str
    reason: str
    decided_at: datetime


class SourceYield(BaseModel):
    source: str
    items: int
    observations: int
    used: int


class Shortlist(BaseModel):
    since: datetime
    until: datetime
    strongest: list[Pick]
    experiments: list[Pick]
    unused_observations: list[Unused]
    strengthened: list[Strengthened]
    decided: list[Decided]
    screened_out: list[ScreenedOut]
    sources: list[SourceYield]
    spent_usd: Decimal


def biggest_unknown(session: Session, opportunity_id) -> str:
    questions = session.scalars(
        select(ResearchQuestion)
        .where(ResearchQuestion.opportunity_id == opportunity_id)
        .order_by(ResearchQuestion.created_at.desc())
    ).all()
    if not questions:
        return "Not researched yet."
    weakest = min(questions, key=lambda q: (q.status == "answered", CONFIDENCE_RANK[q.confidence]))
    if weakest.status == "answered" and weakest.confidence == "high":
        return "Research answered every question with high confidence."
    return weakest.question


def pick(session: Session, opp: Opportunity, sources, observations) -> Pick:
    return Pick(
        id=opp.id,
        title=opp.title,
        status=opp.status,
        opportunity_type=opp.opportunity_type,
        summary=opp.summary,
        why_now=opp.why_now,
        target_user=opp.target_user,
        monetization_hypothesis=opp.monetization_hypothesis,
        time_to_test=opp.time_to_test,
        sources=sources or 0,
        observations=observations or 0,
        biggest_unknown=biggest_unknown(session, opp.id),
        check=note_of(
            session.scalar(
                select(OpportunityCheck).where(OpportunityCheck.opportunity_id == opp.id)
            )
        ),
    )


def rejection_reason(check: OpportunityCheck) -> str:
    if check.crowded_verdict == "fail":
        return check.crowded_reason
    blockers = "; ".join(b.get("detail", "") for b in check.blockers)
    return f"Not doable: {blockers or check.doable_reason}"


def build(session: Session, since: datetime, until: datetime) -> Shortlist:
    window = lambda column: column.between(since, until)  # noqa: E731
    counts = backing()
    linked_in_week = select(OpportunityObservation.opportunity_id).where(
        window(OpportunityObservation.created_at)
    )
    decided_in_week = select(OpportunityFeedback.opportunity_id).where(
        window(OpportunityFeedback.created_at)
    )
    active = session.execute(
        select(Opportunity, counts.c.sources, counts.c.observations)
        .outerjoin(counts, counts.c.opportunity_id == Opportunity.id)
        .where(
            Opportunity.status.in_(OPEN),
            Opportunity.created_at <= until,
            or_(
                window(Opportunity.created_at),
                Opportunity.id.in_(linked_in_week),
                Opportunity.id.in_(decided_in_week),
            ),
        )
        .order_by(
            Opportunity.status.in_(LIKED).desc(),
            func.coalesce(counts.c.sources, 0).desc(),
            func.coalesce(counts.c.observations, 0).desc(),
            Opportunity.created_at.desc(),
        )
    ).all()
    strongest = active[:STRONGEST]
    experiments = [
        row for row in active[STRONGEST:] if row[0].opportunity_type in EXPERIMENT_TYPES
    ][:EXPERIMENTS]

    new_links = func.count(OpportunityObservation.observation_id)
    strengthened = session.execute(
        select(Opportunity, new_links)
        .join(OpportunityObservation, OpportunityObservation.opportunity_id == Opportunity.id)
        .where(Opportunity.created_at < since, window(OpportunityObservation.created_at))
        .group_by(Opportunity.id)
        .order_by(new_links.desc())
    ).all()

    used = select(OpportunityObservation.observation_id)
    unused = session.execute(
        select(Observation, Source.name)
        .join(Source, Source.id == Observation.source_id)
        .where(window(Observation.created_at), Observation.id.not_in(used))
        .order_by(
            (Observation.commercial_signal_score + Observation.change_score).desc(),
            Observation.created_at.desc(),
        )
        .limit(UNUSED)
    ).all()

    latest = (
        select(
            OpportunityFeedback,
            func.row_number()
            .over(
                partition_by=OpportunityFeedback.opportunity_id,
                order_by=OpportunityFeedback.created_at.desc(),
            )
            .label("n"),
        )
        .where(window(OpportunityFeedback.created_at))
        .subquery()
    )
    decided = session.execute(
        select(
            Opportunity.id,
            Opportunity.title,
            latest.c.verdict,
            latest.c.reason,
            latest.c.created_at,
        )
        .join(latest, latest.c.opportunity_id == Opportunity.id)
        .where(latest.c.n == 1, latest.c.verdict.in_(("not_interesting", "park")))
        .order_by(latest.c.created_at.desc())
    ).all()

    screened = session.execute(
        select(Opportunity, OpportunityCheck)
        .join(OpportunityCheck, OpportunityCheck.opportunity_id == Opportunity.id)
        .where(
            OpportunityCheck.outcome == "screened_out",
            Opportunity.status == "screened_out",
            window(OpportunityCheck.created_at),
        )
        .order_by(OpportunityCheck.created_at.desc())
    ).all()

    items = (
        select(RawItem.source_id, func.count().label("n"))
        .where(window(RawItem.fetched_at))
        .group_by(RawItem.source_id)
        .subquery()
    )
    observed = (
        select(
            Observation.source_id,
            func.count().label("n"),
            func.count(func.distinct(OpportunityObservation.observation_id)).label("used"),
        )
        .outerjoin(OpportunityObservation, OpportunityObservation.observation_id == Observation.id)
        .where(window(Observation.created_at))
        .group_by(Observation.source_id)
        .subquery()
    )
    yields = session.execute(
        select(
            Source.name,
            func.coalesce(items.c.n, 0),
            func.coalesce(observed.c.n, 0),
            func.coalesce(observed.c.used, 0),
        )
        .outerjoin(items, items.c.source_id == Source.id)
        .outerjoin(observed, observed.c.source_id == Source.id)
        .where(or_(items.c.n > 0, observed.c.n > 0))
        .order_by(func.coalesce(observed.c.used, 0).desc(), func.coalesce(observed.c.n, 0).desc())
    ).all()

    spent = sum(
        session.scalar(
            select(func.coalesce(func.sum(model.cost_usd), 0)).where(window(model.created_at))
        )
        for model in (LlmCall, WebSearch)
    )

    return Shortlist(
        since=since,
        until=until,
        strongest=[pick(session, *row) for row in strongest],
        experiments=[pick(session, *row) for row in experiments],
        unused_observations=[
            Unused(
                title=obs.title,
                summary=obs.summary,
                evidence_quote=obs.evidence_quote,
                source=name,
                source_url=obs.source_url,
            )
            for obs, name in unused
        ],
        strengthened=[
            Strengthened(id=o.id, title=o.title, status=o.status, new_observations=n)
            for o, n in strengthened
        ],
        decided=[
            Decided(id=i, title=t, verdict=v, reason=r, decided_at=at) for i, t, v, r, at in decided
        ],
        screened_out=[
            ScreenedOut(id=o.id, title=o.title, reason=rejection_reason(c), decided_at=c.created_at)
            for o, c in screened
        ],
        sources=[
            SourceYield(source=name, items=i, observations=o, used=u) for name, i, o, u in yields
        ],
        spent_usd=Decimal(spent).quantize(Decimal("0.0001")),
    )


@router.get("", response_model=Shortlist)
def shortlist(session: DB, weeks_back: Annotated[int, Query(ge=0, le=52)] = 0):
    until = datetime.now(UTC) - timedelta(weeks=weeks_back)
    try:
        return build(session, until - timedelta(days=7), until)
    except SQLAlchemyError:
        raise HTTPException(503, "The shortlist is temporarily unavailable.") from None
