import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.models import (
    Observation,
    Opportunity,
    OpportunityFeedback,
    OpportunityObservation,
    ResearchQuestion,
    Run,
    Source,
    Task,
)
from app.orchestration.queue import start_run
from app.orchestration.research import PLAN, plan_researching

router = APIRouter(prefix="/api/opportunities", tags=["opportunities"])
DB = Annotated[Session, Depends(get_session)]

Verdict = Literal["interesting", "not_interesting", "park"]
STATUS_FOR = {"interesting": "promising", "not_interesting": "rejected", "park": "parked"}
VIEWS = {
    "new": ["candidate"],
    "interesting": ["promising", "researching", "validating", "build"],
    "parked": ["parked"],
    "rejected": ["rejected"],
}


class OpportunitySummary(BaseModel):
    id: uuid.UUID
    title: str
    summary: str
    status: str
    opportunity_type: str
    sources: int
    observations: int
    created_at: datetime


class Evidence(BaseModel):
    title: str
    summary: str
    evidence_quote: str | None
    source: str
    source_url: str
    observed_at: datetime


class FeedbackEntry(BaseModel):
    verdict: Verdict
    reason: str
    created_at: datetime


class ResearchSource(BaseModel):
    url: str
    title: str
    quote: str


class ResearchView(BaseModel):
    question_type: str
    question: str
    status: str
    finding: str
    confidence: str | None
    sources: list[ResearchSource]
    created_at: datetime


class OpportunityDetail(OpportunitySummary):
    target_user: str
    problem_or_behavior: str
    proposed_mechanism: str
    why_now: str
    distribution_hypothesis: str
    monetization_hypothesis: str
    time_to_test: str
    evidence: list[Evidence]
    feedback: list[FeedbackEntry]
    research: list[ResearchView]
    researching: bool


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Verdict
    reason: str = Field(default="", max_length=2000)


def backing():
    """Independent sources and observations behind each opportunity."""
    return (
        select(
            OpportunityObservation.opportunity_id,
            func.count(func.distinct(Observation.source_id)).label("sources"),
            func.count(Observation.id).label("observations"),
        )
        .join(Observation, Observation.id == OpportunityObservation.observation_id)
        .group_by(OpportunityObservation.opportunity_id)
        .subquery()
    )


def summary_of(opp: Opportunity, sources, observations) -> dict:
    return dict(
        id=opp.id,
        title=opp.title,
        summary=opp.summary,
        status=opp.status,
        opportunity_type=opp.opportunity_type,
        sources=sources or 0,
        observations=observations or 0,
        created_at=opp.created_at,
    )


@router.get("", response_model=list[OpportunitySummary])
def list_opportunities(
    session: DB,
    view: Annotated[Literal["new", "interesting", "parked", "rejected", "all"], Query()] = "new",
):
    counts = backing()
    query = select(Opportunity, counts.c.sources, counts.c.observations).outerjoin(
        counts, counts.c.opportunity_id == Opportunity.id
    )
    if view != "all":
        query = query.where(Opportunity.status.in_(VIEWS[view]))
    try:
        rows = session.execute(
            query.order_by(
                func.coalesce(counts.c.sources, 0).desc(), Opportunity.created_at.desc()
            ).limit(200)
        ).all()
    except SQLAlchemyError:
        raise HTTPException(503, "Opportunities are temporarily unavailable.") from None
    return [OpportunitySummary(**summary_of(*row)) for row in rows]


def detail(session: Session, opportunity_id: uuid.UUID) -> OpportunityDetail:
    counts = backing()
    row = session.execute(
        select(Opportunity, counts.c.sources, counts.c.observations)
        .outerjoin(counts, counts.c.opportunity_id == Opportunity.id)
        .where(Opportunity.id == opportunity_id)
    ).first()
    if row is None:
        raise HTTPException(404, "Opportunity not found")
    opp = row[0]
    evidence = session.execute(
        select(Observation, Source.name)
        .join(OpportunityObservation, OpportunityObservation.observation_id == Observation.id)
        .join(Source, Source.id == Observation.source_id)
        .where(OpportunityObservation.opportunity_id == opp.id)
        .order_by(Observation.observed_at.desc())
    ).all()
    feedback = session.scalars(
        select(OpportunityFeedback)
        .where(OpportunityFeedback.opportunity_id == opp.id)
        .order_by(OpportunityFeedback.created_at.desc())
    )
    research = session.scalars(
        select(ResearchQuestion)
        .where(ResearchQuestion.opportunity_id == opp.id)
        .order_by(ResearchQuestion.created_at.desc(), ResearchQuestion.question)
    )
    planning = (
        select(Task.id)
        .where(
            Task.kind == PLAN,
            Task.status.in_(("pending", "running")),
            Task.input["opportunity"].astext == str(opp.id),
        )
        .exists()
    )
    answering = (
        select(ResearchQuestion.id)
        .join(Run, Run.id == ResearchQuestion.run_id)
        .where(
            ResearchQuestion.opportunity_id == opp.id,
            ResearchQuestion.status == "pending",
            Run.status == "running",
        )
        .exists()
    )
    return OpportunityDetail(
        **summary_of(*row),
        researching=session.scalar(select(planning | answering)),
        target_user=opp.target_user,
        problem_or_behavior=opp.problem_or_behavior,
        proposed_mechanism=opp.proposed_mechanism,
        why_now=opp.why_now,
        distribution_hypothesis=opp.distribution_hypothesis,
        monetization_hypothesis=opp.monetization_hypothesis,
        time_to_test=opp.time_to_test,
        evidence=[
            Evidence(
                title=obs.title,
                summary=obs.summary,
                evidence_quote=obs.evidence_quote,
                source=name,
                source_url=obs.source_url,
                observed_at=obs.observed_at,
            )
            for obs, name in evidence
        ],
        feedback=[
            FeedbackEntry(verdict=f.verdict, reason=f.reason, created_at=f.created_at)
            for f in feedback
        ],
        research=[
            ResearchView(
                question_type=q.question_type,
                question=q.question,
                status=q.status,
                finding=q.finding,
                confidence=q.confidence,
                sources=q.sources,
                created_at=q.created_at,
            )
            for q in research
        ],
    )


def start_research(session: Session, opportunity_id: uuid.UUID) -> None:
    """A run of its own, so research does not wait for the next daily collection."""
    run = start_run(
        session, workflow="research", key=f"research:{uuid.uuid4()}", stage="researching"
    )
    run.params = {"research_opportunities": [str(opportunity_id)]}
    run.budget_usd = Decimal(str(Settings().run_budget_usd()))
    plan_researching(session, run)


@router.get("/{opportunity_id}", response_model=OpportunityDetail)
def get_opportunity(opportunity_id: uuid.UUID, session: DB):
    try:
        return detail(session, opportunity_id)
    except SQLAlchemyError:
        raise HTTPException(503, "This opportunity is temporarily unavailable.") from None


@router.post("/{opportunity_id}/feedback", response_model=OpportunityDetail)
def give_feedback(
    opportunity_id: uuid.UUID,
    feedback: FeedbackIn,
    session: DB,
    x_requested_with: Annotated[str | None, Header()] = None,
):
    # A custom header prevents cross-origin browser form writes. No CORS is enabled.
    if x_requested_with != "OpportunityEngine":
        raise HTTPException(403, "A same-origin application request is required.")
    try:
        opp = session.get(Opportunity, opportunity_id)
        if opp is None:
            raise HTTPException(404, "Opportunity not found")
        session.add(
            OpportunityFeedback(
                opportunity_id=opp.id, verdict=feedback.verdict, reason=feedback.reason.strip()
            )
        )
        opp.status = STATUS_FOR[feedback.verdict]
        researched = session.scalar(
            select(ResearchQuestion.id).where(ResearchQuestion.opportunity_id == opp.id).limit(1)
        )
        if feedback.verdict == "interesting" and researched is None:
            start_research(session, opp.id)
        session.commit()
        return detail(session, opp.id)
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(503, "Feedback could not be saved. Please try again.") from None


@router.post("/{opportunity_id}/research", response_model=OpportunityDetail)
def research_again(
    opportunity_id: uuid.UUID,
    session: DB,
    x_requested_with: Annotated[str | None, Header()] = None,
):
    if x_requested_with != "OpportunityEngine":
        raise HTTPException(403, "A same-origin application request is required.")
    try:
        if session.get(Opportunity, opportunity_id) is None:
            raise HTTPException(404, "Opportunity not found")
        start_research(session, opportunity_id)
        session.commit()
        return detail(session, opportunity_id)
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(503, "Research could not be started. Please try again.") from None
