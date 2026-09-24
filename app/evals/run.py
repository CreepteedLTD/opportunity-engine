"""Run the labelled dataset through the extractor and report how it did.

    python -m app.evals.run --route ollama:llama3.2

Cached calls make a repeat of the same dataset, model and prompt version free.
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
from app.evals.score import ItemResult, score
from app.llm.gateway import BudgetExceeded, Gateway, UnusableReply
from app.llm.provider import OpenAICompatible, ProviderError
from app.logging import configure_logging
from app.models import LlmCall
from app.orchestration.extract import (
    PROMPT_VERSION,
    Extraction,
    is_grounded,
    messages_for,
    normalize,
)
from app.orchestration.queue import start_run

logger = logging.getLogger(__name__)
DATASET = Path("evals/dataset.json")
REPORTS = Path("evals/reports")


async def run_dataset(
    session: Session,
    run,
    dataset: dict,
    gateway: Gateway,
    *,
    model: str,
    prompt_version: str = PROMPT_VERSION,
):
    results = []
    for entry in dataset["items"]:
        item = SimpleNamespace(
            title=entry["title"], content=entry["content"], url=entry["url"], id=entry["id"]
        )
        result = ItemResult(id=entry["id"], expect=entry["expect"])
        step_key = f"eval:{dataset['version']}:{entry['id']}:{model}:{prompt_version}"
        try:
            extraction = await gateway.complete(
                session,
                run=run,
                step_key=step_key,
                purpose="extract",
                prompt_version=prompt_version,
                messages=messages_for(item, prompt_version=prompt_version),
                schema=Extraction,
                model=model,
            )
        except (UnusableReply, ProviderError, BudgetExceeded) as failure:
            result.error = f"{type(failure).__name__}"
            results.append(result)
            continue
        call = session.scalar(select(LlmCall).where(LlmCall.step_key == step_key))
        if call is not None:
            result.cost_usd = call.cost_usd
            result.latency_ms = call.latency_ms
        for draft in extraction.observations:
            if is_grounded(item, draft):
                result.grounded += 1
                result.observations.append(draft)
                if normalize(draft.evidence_quote) == normalize(item.title):
                    result.restated += 1
            else:
                result.ungrounded += 1
        results.append(result)
    return score(results)


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the extractor on the labelled dataset")
    parser.add_argument("--route", help="Override LLM_ROUTE_EXTRACT, e.g. ollama:llama3.2")
    parser.add_argument("--budget", type=float, default=1.0, help="Dollars this eval may spend")
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--prompt", default=PROMPT_VERSION, help="Prompt version to score")
    args = parser.parse_args()

    settings = Settings(**({"llm_route_extract": args.route} if args.route else {}))
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    dataset = json.loads(args.dataset.read_text())
    provider_name, model = settings.route("extract")

    async def go() -> dict:
        engine = build_engine(settings)
        async with httpx.AsyncClient(timeout=180) as client:
            if provider_name == "openrouter":
                key = settings.openrouter_api_key
                provider = OpenAICompatible(
                    client,
                    base_url=settings.openrouter_base_url,
                    api_key=key.get_secret_value() if key else None,
                )
            else:
                provider = OpenAICompatible(client, base_url=settings.ollama_base_url)
            gateway = Gateway(
                provider,
                prices=settings.llm_prices,
                estimate_usd=Decimal(str(settings.llm_estimate_usd)),
            )
            with Session(engine) as session:
                run = start_run(
                    session,
                    workflow="eval",
                    key=f"eval:{dataset['version']}:{model}:{args.prompt}",
                )
                run.budget_usd = Decimal(str(args.budget))
                session.commit()
                try:
                    return await run_dataset(
                        session, run, dataset, gateway, model=model, prompt_version=args.prompt
                    )
                finally:
                    run.status = "succeeded"
                    run.finished_at = datetime.now(UTC)
                    session.commit()
                    engine.dispose()

    report = asyncio.run(go())
    report |= {
        "dataset": dataset["version"],
        "route": f"{provider_name}:{model}",
        "prompt_version": args.prompt,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    slug = f"{model}-{args.prompt}".replace("/", "-").replace(":", "-")
    name = f"{datetime.now(UTC):%Y%m%d-%H%M}-{slug}.json"
    (REPORTS / name).write_text(json.dumps(report, indent=1))
    summary = {k: report[k] for k in report if k != "details"}
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
