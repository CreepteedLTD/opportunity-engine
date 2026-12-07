"""Research an opportunity the user found interesting: ask questions, search, answer.

The planner is one model call per opportunity. Each question then gets its own task:
its searches go through the search gateway, and its answer may only cite quotes that
appear in the results it was shown.
"""

import logging
import uuid
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.collectors.normalize import plain_text
from app.llm.gateway import BudgetExceeded
from app.models import (
    LlmCall,
    Observation,
    Opportunity,
    OpportunityObservation,
    ResearchQuestion,
    Run,
    Task,
)
from app.orchestration.extract import load_prompt, normalize
from app.orchestration.queue import enqueue
from app.search.provider import SearchError

logger = logging.getLogger(__name__)

PLAN = "plan_research"
ANSWER = "answer_research_question"
PLAN_TIMEOUT_S = 120
ANSWER_TIMEOUT_S = 180
PLANNER_VERSION = "research_planner_v1"
ANSWERER_VERSION = "research_answerer_v1"
DEFAULT_LIMIT = 2
RESULTS_PER_QUERY = 5

QuestionType = Literal[
    "competitors",
    "pricing",
    "market",
    "users",
    "distribution",
    "technology",
    "reviews",
    "regulation",
    "business_model",
    "validation",
    "other",
]


class PlannedQuestion(BaseModel):
    question_type: QuestionType
    question: str
    queries: list[str] = Field(min_length=1, max_length=3)


class ResearchPlan(BaseModel):
    questions: list[PlannedQuestion] = Field(min_length=1, max_length=4)


class Citation(BaseModel):
    ref: str
    quote: str


class Answer(BaseModel):
    finding: str
    citations: list[Citation] = Field(default_factory=list, max_length=6)
    confidence: Literal["low", "medium", "high"]
    answered: bool


def plan_researching(session: Session, run: Run) -> None:
    """Interesting opportunities nobody has researched yet, or the ones a run names."""
    params = run.params or {}
    named = params.get("research_opportunities")
    if named:
        chosen = [uuid.UUID(i) for i in named]
    else:
        limit = params.get("research_limit", DEFAULT_LIMIT)
        if not limit:
            return
        researched = exists().where(ResearchQuestion.opportunity_id == Opportunity.id)
        chosen = session.scalars(
            select(Opportunity.id)
            .where(Opportunity.status == "promising", ~researched)
            .order_by(Opportunity.updated_at.desc())
            .limit(limit)
        )
    for opportunity_id in chosen:
        enqueue(
            session,
            run,
            kind=PLAN,
            key=f"research:{run.key}:{opportunity_id}",
            input={"opportunity": str(opportunity_id)},
            timeout_s=PLAN_TIMEOUT_S,
        )


def describe(opp: Opportunity) -> str:
    return "\n".join(
        [
            f"Title: {opp.title}",
            f"Summary: {opp.summary}",
            f"Target user: {opp.target_user}",
            f"Problem or behaviour: {opp.problem_or_behavior}",
            f"Mechanism: {opp.proposed_mechanism}",
            f"Distribution: {opp.distribution_hypothesis}",
            f"Money: {opp.monetization_hypothesis}",
        ]
    )


def planner_messages(session: Session, opp: Opportunity) -> list[dict]:
    evidence = session.scalars(
        select(Observation)
        .join(OpportunityObservation, OpportunityObservation.observation_id == Observation.id)
        .where(OpportunityObservation.opportunity_id == opp.id)
        .limit(8)
    )
    lines = [describe(opp), "", "Evidence:"]
    lines += [f'- {obs.title}: "{obs.evidence_quote}"' for obs in evidence]
    return [
        {"role": "system", "content": load_prompt(PLANNER_VERSION)},
        {"role": "user", "content": "\n".join(lines)},
    ]


def call_id(session: Session, step_key: str):
    return session.scalar(select(LlmCall.id).where(LlmCall.step_key == step_key))


def plan_handler(gateway, *, model: str):
    async def handle(session: Session, task: Task) -> dict:
        run = session.get(Run, task.run_id)
        opp = session.get(Opportunity, uuid.UUID(task.input["opportunity"]))
        if opp is None:
            return {"questions": 0, "skipped": "opportunity_gone"}
        step_key = f"{task.key}:plan"
        try:
            plan = await gateway.complete(
                session,
                run=run,
                step_key=step_key,
                purpose="research",
                prompt_version=PLANNER_VERSION,
                messages=planner_messages(session, opp),
                schema=ResearchPlan,
                model=model,
                task_id=task.id,
            )
        except BudgetExceeded:
            return {"questions": 0, "skipped": "budget_exhausted"}
        llm_call = call_id(session, step_key)
        for n, planned in enumerate(plan.questions, start=1):
            question = ResearchQuestion(
                opportunity_id=opp.id,
                run_id=run.id,
                question_type=planned.question_type,
                question=planned.question,
                queries=planned.queries,
                prompt_version=PLANNER_VERSION,
                llm_call_id=llm_call,
            )
            session.add(question)
            session.flush()
            enqueue(
                session,
                run,
                kind=ANSWER,
                key=f"{task.key}:q{n}",
                input={"question": str(question.id)},
                timeout_s=ANSWER_TIMEOUT_S,
            )
        return {"questions": len(plan.questions)}

    return handle


def labelled_results(pages) -> dict:
    labelled, seen = {}, set()
    for page in pages:
        for found in page:
            if found.url in seen:
                continue
            seen.add(found.url)
            excerpts = dict.fromkeys(
                plain_text(text) for text in (found.snippet, *found.extra_snippets)
            )
            labelled[f"R{len(labelled) + 1}"] = {
                "title": plain_text(found.title),
                "url": found.url,
                "text": "\n".join(e for e in excerpts if e),
            }
    return labelled


def answer_messages(opp: Opportunity, question: ResearchQuestion, results: dict) -> list[dict]:
    lines = [f"Opportunity: {opp.title} — {opp.summary}", f"Question: {question.question}", ""]
    for label, r in results.items():
        lines += [f"{label} {r['title']} ({r['url']})", f"   {r['text']}"]
    return [
        {"role": "system", "content": load_prompt(ANSWERER_VERSION)},
        {"role": "user", "content": "\n".join(lines)},
    ]


def grounded_sources(answer: Answer, results: dict) -> list[dict]:
    kept = []
    for citation in answer.citations:
        result = results.get(citation.ref)
        quote = normalize(citation.quote)
        if result and quote and quote in normalize(f"{result['title']} {result['text']}"):
            kept.append({"url": result["url"], "title": result["title"], "quote": citation.quote})
    return kept


def answer_handler(gateway, *, model: str, search_gateway=None):
    async def handle(session: Session, task: Task) -> dict:
        run = session.get(Run, task.run_id)
        question = session.get(ResearchQuestion, uuid.UUID(task.input["question"]))
        if question is None:
            return {"skipped": "question_gone"}
        if search_gateway is None:
            question.status = "failed"
            question.finding = "Web search is not configured, so this was not researched."
            question.completed_at = func.now()
            return {"skipped": "no_search"}
        pages = []
        for n, query in enumerate(question.queries):
            try:
                pages.append(
                    await search_gateway.search(
                        session,
                        run=run,
                        step_key=f"{task.key}:search{n}",
                        query=query,
                        purpose="research",
                        count=RESULTS_PER_QUERY,
                        task_id=task.id,
                    )
                )
            except (SearchError, BudgetExceeded):
                continue
        results = labelled_results(pages)
        if not results:
            question.status = "failed"
            question.finding = "The searches returned nothing usable."
            question.completed_at = func.now()
            return {"results": 0}
        opp = session.get(Opportunity, question.opportunity_id)
        step_key = f"{task.key}:answer"
        try:
            answer = await gateway.complete(
                session,
                run=run,
                step_key=step_key,
                purpose="research",
                prompt_version=ANSWERER_VERSION,
                messages=answer_messages(opp, question, results),
                schema=Answer,
                model=model,
                task_id=task.id,
            )
        except BudgetExceeded:
            return {"results": len(results), "skipped": "budget_exhausted"}
        sources = grounded_sources(answer, results)
        question.finding = answer.finding
        question.sources = sources
        question.llm_call_id = call_id(session, step_key)
        if answer.answered and sources:
            question.status = "answered"
            question.confidence = answer.confidence
        else:
            question.status = "inconclusive"
            question.confidence = "low"
        question.completed_at = func.now()
        return {
            "results": len(results),
            "cited": len(sources),
            "ungrounded": len(answer.citations) - len(sources),
        }

    return handle
