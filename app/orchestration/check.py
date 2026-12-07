"""Check each new idea once: is the market already full, and could one person build it?

One model call writes searches for existing products, the search gateway runs them, and
a second call judges both checks. Products count only when their quote is in a result.
"""

import argparse
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from app.llm.gateway import BudgetExceeded
from app.models import Opportunity, OpportunityCheck, Run, Task
from app.orchestration.extract import load_prompt, normalize
from app.orchestration.queue import enqueue, start_run
from app.orchestration.research import call_id, describe, labelled_results
from app.search.provider import SearchError

CHECK = "check_opportunity"
QUERIES_VERSION = "opportunity_check_queries_v1"
CHECKER_VERSION = "opportunity_checker_v7"
CROWDED_AT = 12
RESULTS_PER_QUERY = 10
CHECK_TIMEOUT_S = 240


class CheckQueries(BaseModel):
    queries: list[str] = Field(min_length=1, max_length=3)


class Competitor(BaseModel):
    ref: str
    name: str
    price: str | None = None
    quote: str


class ListArticle(BaseModel):
    ref: str
    products: list[str] = Field(default_factory=list)
    quote: str


class Giant(BaseModel):
    ref: str
    who: str
    quote: str


class Blocker(BaseModel):
    kind: Literal[
        "licence", "hardware", "expertise", "forbidden", "local_knowledge", "vendor_will_build"
    ]
    detail: str


class Judgement(BaseModel):
    competitors: list[Competitor] = Field(default_factory=list)
    list_articles: list[ListArticle] = Field(default_factory=list)
    giant_gives_free: Giant | None = None
    crowded_reason: str
    doable: Literal["pass", "fail", "unsure"]
    blockers: list[Blocker] = Field(default_factory=list)
    doable_reason: str


def found_in(results: dict, ref: str, *phrases: str) -> dict | None:
    result = results.get(ref)
    if result is None:
        return None
    text = normalize(f"{result['title']} {result['text']}")
    if all(normalize(p) and normalize(p) in text for p in phrases):
        return result
    return None


def verdicts(judgement: Judgement, results: dict) -> dict:
    competitors = []
    for c in judgement.competitors:
        result = found_in(results, c.ref, c.quote, c.name)
        if result:
            competitors.append(
                {"name": c.name, "url": result["url"], "price": c.price, "quote": c.quote}
            )
    articles = []
    for a in judgement.list_articles:
        result = found_in(results, a.ref, a.quote)
        if result:
            named = [p for p in a.products if found_in(results, a.ref, p)]
            articles.append({"url": result["url"], "products": named, "quote": a.quote})
    names = {c["name"].strip().casefold() for c in competitors}
    names |= {p.strip().casefold() for a in articles for p in a["products"]}
    giant = judgement.giant_gives_free
    if giant and not found_in(results, giant.ref, giant.quote):
        giant = None

    if giant:
        crowded = "fail"
        crowded_reason = f"{giant.who} already does this for free. {judgement.crowded_reason}"
    else:
        crowded = "fail" if len(names) >= CROWDED_AT else "pass"
        crowded_reason = f"{len(names)} similar products found. {judgement.crowded_reason}"

    doable = judgement.doable
    if doable == "fail" and not judgement.blockers:
        doable = "unsure"

    if "fail" in (crowded, doable):
        outcome = "screened_out"
    elif "unsure" in (crowded, doable):
        outcome = "unchecked"
    else:
        outcome = "passed"
    return {
        "outcome": outcome,
        "crowded_verdict": crowded,
        "crowded_reason": crowded_reason.strip(),
        "doable_verdict": doable,
        "doable_reason": judgement.doable_reason,
        "competitors": competitors,
        "list_articles": articles,
        "blockers": [b.model_dump() for b in judgement.blockers] if doable == "fail" else [],
    }


def unchecked(reason: str) -> dict:
    return {
        "outcome": "unchecked",
        "crowded_verdict": "unsure",
        "crowded_reason": reason,
        "doable_verdict": "unsure",
        "doable_reason": reason,
    }


def plan_checking(session: Session, run: Run) -> None:
    named = (run.params or {}).get("check_opportunities")
    if named:
        chosen = [uuid.UUID(i) for i in named]
    else:
        checked = exists().where(OpportunityCheck.opportunity_id == Opportunity.id)
        chosen = session.scalars(
            select(Opportunity.id)
            .where(Opportunity.status == "candidate", ~checked)
            .order_by(Opportunity.created_at)
        )
    for opportunity_id in chosen:
        enqueue(
            session,
            run,
            kind=CHECK,
            key=f"check:{opportunity_id}",
            input={"opportunity": str(opportunity_id)},
            timeout_s=CHECK_TIMEOUT_S,
        )


def queries_messages(opp: Opportunity) -> list[dict]:
    return [
        {"role": "system", "content": load_prompt(QUERIES_VERSION)},
        {"role": "user", "content": describe(opp)},
    ]


def judge_messages(opp: Opportunity, results: dict, version: str = CHECKER_VERSION) -> list:
    lines = [describe(opp), "", "Search results:"]
    for label, r in results.items():
        lines += [f"{label} {r['title']} ({r['url']})", f"   {r['text']}"]
    return [
        {"role": "system", "content": load_prompt(version)},
        {"role": "user", "content": "\n".join(lines)},
    ]


async def judge(
    session,
    gateway,
    search_gateway,
    *,
    run,
    opp,
    model,
    search_key: str,
    call_key: str,
    version: str = CHECKER_VERSION,
    task_id=None,
) -> tuple[dict, str | None]:
    """Search and judge one idea. Returns the check's values and the judging step key."""
    if search_gateway is None:
        return unchecked("Web search is not configured, so this was not checked."), None
    try:
        planned = await gateway.complete(
            session,
            run=run,
            step_key=f"{search_key}:queries",
            purpose="check",
            prompt_version=QUERIES_VERSION,
            messages=queries_messages(opp),
            schema=CheckQueries,
            model=model,
            task_id=task_id,
        )
    except BudgetExceeded:
        return unchecked("The run's budget ran out before this was checked."), None
    pages = []
    for n, query in enumerate(planned.queries):
        try:
            pages.append(
                await search_gateway.search(
                    session,
                    run=run,
                    step_key=f"{search_key}:search{n}",
                    query=query,
                    purpose="check",
                    count=RESULTS_PER_QUERY,
                    task_id=task_id,
                )
            )
        except (SearchError, BudgetExceeded):
            continue
    results = labelled_results(pages)
    if not results:
        return unchecked("The searches returned nothing usable."), None
    step_key = f"{call_key}:judge"
    try:
        judgement = await gateway.complete(
            session,
            run=run,
            step_key=step_key,
            purpose="check",
            prompt_version=version,
            messages=judge_messages(opp, results, version),
            schema=Judgement,
            model=model,
            task_id=task_id,
        )
    except BudgetExceeded:
        return unchecked("The run's budget ran out before this was checked."), None
    return verdicts(judgement, results), step_key


def check_handler(gateway, *, model: str, search_gateway=None):
    async def handle(session: Session, task: Task) -> dict:
        run = session.get(Run, task.run_id)
        opp = session.get(Opportunity, uuid.UUID(task.input["opportunity"]))
        if opp is None:
            return {"skipped": "opportunity_gone"}
        if session.scalar(
            select(OpportunityCheck.id).where(OpportunityCheck.opportunity_id == opp.id)
        ):
            return {"skipped": "already_checked"}
        if opp.status != "candidate":
            return {"skipped": "not_a_candidate"}
        version = (run.params or {}).get("checker_prompt_version", CHECKER_VERSION)
        values, step_key = await judge(
            session,
            gateway,
            search_gateway,
            run=run,
            opp=opp,
            model=model,
            search_key=task.key,
            call_key=task.key,
            version=version,
            task_id=task.id,
        )
        session.add(
            OpportunityCheck(
                opportunity_id=opp.id,
                run_id=run.id,
                prompt_version=version,
                llm_call_id=call_id(session, step_key) if step_key else None,
                **values,
            )
        )
        if values["outcome"] == "screened_out":
            session.execute(
                update(Opportunity)
                .where(Opportunity.id == opp.id, Opportunity.status == "candidate")
                .values(status="screened_out")
            )
        return {"outcome": values["outcome"]}

    return handle


def start_backfill(session: Session, settings) -> Run:
    from app.config import profile_params

    key = f"check:backfill:{datetime.now(UTC):%Y-%m-%dT%H:%M:%S}"
    run = start_run(session, workflow="check", key=key, stage="checking")
    run.budget_usd = Decimal(str(settings.daily_llm_budget_usd))
    run.params = profile_params(settings)
    session.flush()
    plan_checking(session, run)
    return run


def backfill() -> None:
    from app.config import Settings
    from app.database import build_engine

    settings = Settings()
    with Session(build_engine(settings)) as session:
        run = start_backfill(session, settings)
        session.commit()
        print(f"Started {run.key}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    if parser.parse_args().backfill:
        backfill()
