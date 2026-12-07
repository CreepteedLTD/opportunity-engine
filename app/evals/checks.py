"""Score the crowded-and-doable check against the user's own verdicts.

    python -m app.evals.checks seed      # write evals/checks.json from current ideas
    python -m app.evals.checks export    # add ideas the user brought back
    python -m app.evals.checks run --prompt opportunity_checker_v1 --budget 0.5

Searches and query-writing are keyed by item only, so every prompt version judges the
same results and only the first run pays for them.
"""

import argparse
import asyncio
import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import build_engine
from app.llm.gateway import UnusableReply
from app.llm.provider import ProviderError
from app.logging import configure_logging
from app.models import LlmCall, Opportunity, OpportunityCheck
from app.orchestration.check import CHECKER_VERSION, judge
from app.orchestration.queue import start_run
from app.orchestration.service import gateway_for
from app.search.gateway import search_gateway_for

DATASET = Path("evals/checks.json")
REPORTS = Path("evals/reports")
FIELDS = (
    "title",
    "summary",
    "target_user",
    "problem_or_behavior",
    "proposed_mechanism",
    "distribution_hypothesis",
    "monetization_hypothesis",
)


def as_item(opp: Opportunity, expect: dict) -> dict:
    return (
        {"id": str(opp.id)}
        | {f: getattr(opp, f) for f in FIELDS}
        | {
            "expect": expect,
            "reason": "",
        }
    )


def seed(session: Session, path: Path = DATASET) -> None:
    ideas = session.scalars(
        select(Opportunity)
        .where(Opportunity.status.in_(("candidate", "screened_out")))
        .order_by(Opportunity.created_at)
    )
    items = [as_item(o, {"crowded": None, "doable": None}) for o in ideas]
    data = {"version": "v1", "created": datetime.now(UTC).date().isoformat(), "items": items}
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def export(session: Session, path: Path = DATASET) -> None:
    data = json.loads(path.read_text())
    known = {i["id"] for i in data["items"]}
    overridden = session.execute(
        select(Opportunity, OpportunityCheck)
        .join(OpportunityCheck, OpportunityCheck.opportunity_id == Opportunity.id)
        .where(OpportunityCheck.overridden_at.is_not(None))
        .order_by(OpportunityCheck.overridden_at)
    ).all()
    for opp, check in overridden:
        if str(opp.id) in known:
            continue
        expect = {
            "crowded": "pass" if check.crowded_verdict == "fail" else None,
            "doable": "pass" if check.doable_verdict == "fail" else None,
        }
        data["items"].append(as_item(opp, expect))
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def score(items: list[dict], results: list[dict]) -> dict:
    by_id = {r["id"]: r for r in results}
    report = {"items": len(items), "wrong_rejections": 0, "wrong_passes": 0, "unchecked": 0}
    report["unlabelled"] = 0
    agree = {"crowded": [0, 0], "doable": [0, 0]}
    for item in items:
        expect, got = item["expect"], by_id.get(item["id"])
        if not any(expect.values()):
            report["unlabelled"] += 1
            continue
        if got is None or got["outcome"] == "unchecked":
            report["unchecked"] += 1
            continue
        for check in ("crowded", "doable"):
            verdict = got[f"{check}_verdict"]
            if expect[check] and verdict != "unsure":
                agree[check][1] += 1
                agree[check][0] += verdict == expect[check]
        if got["outcome"] == "screened_out" and any(
            expect[c] == "pass" and got[f"{c}_verdict"] == "fail" for c in agree
        ):
            report["wrong_rejections"] += 1
        if got["outcome"] == "passed" and "fail" in expect.values():
            report["wrong_passes"] += 1
    for check, (hit, total) in agree.items():
        report[f"{check}_agreement"] = f"{hit}/{total}"
    return report


async def run_dataset(session, run, dataset, gateway, search, *, model, version) -> list[dict]:
    results = []
    for entry in dataset["items"]:
        opp = SimpleNamespace(**{f: entry.get(f, "") for f in FIELDS})
        try:
            values, step_key = await judge(
                session,
                gateway,
                search,
                run=run,
                opp=opp,
                model=model,
                search_key=f"evalcheck:{entry['id']}",
                call_key=f"evalcheck:{entry['id']}:{model}:{version}",
                version=version,
            )
        except (UnusableReply, ProviderError) as failure:
            values = {"outcome": "unchecked", "crowded_verdict": "unsure"}
            values |= {"doable_verdict": "unsure", "error": type(failure).__name__}
            step_key = None
        call = step_key and session.scalar(select(LlmCall).where(LlmCall.step_key == step_key))
        session.commit()
        results.append(
            {"id": entry["id"], "title": entry["title"], "expect": entry["expect"]}
            | values
            | {"cost_usd": str(call.cost_usd) if call else None}
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the sanity check on labelled ideas")
    parser.add_argument("action", choices=("seed", "export", "run"))
    parser.add_argument("--prompt", default=CHECKER_VERSION)
    parser.add_argument("--budget", type=float, default=0.5)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    args = parser.parse_args()

    settings = Settings()
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    engine = build_engine(settings)
    if args.action in ("seed", "export"):
        with Session(engine) as session:
            (seed if args.action == "seed" else export)(session, args.dataset)
        print(f"Wrote {args.dataset}")
        return

    dataset = json.loads(args.dataset.read_text())
    _, model = settings.route("research")

    async def go() -> list[dict]:
        async with httpx.AsyncClient(timeout=180) as client:
            gateway, _ = gateway_for(settings, client, "research")
            search = search_gateway_for(settings, client)
            with Session(engine) as session:
                stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%S}"
                run = start_run(session, workflow="eval", key=f"evalcheck:{args.prompt}:{stamp}")
                run.budget_usd = Decimal(str(args.budget))
                session.commit()
                try:
                    return await run_dataset(
                        session, run, dataset, gateway, search, model=model, version=args.prompt
                    )
                finally:
                    run.status = "succeeded"
                    run.finished_at = datetime.now(UTC)
                    session.commit()

    results = asyncio.run(go())
    report = score(dataset["items"], results) | {
        "prompt_version": args.prompt,
        "model": model,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "details": results,
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(UTC):%Y%m%d-%H%M}-checks-{args.prompt}.json"
    (REPORTS / name).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in report.items() if k != "details"}, indent=1))
    print(REPORTS / name)


if __name__ == "__main__":
    main()
