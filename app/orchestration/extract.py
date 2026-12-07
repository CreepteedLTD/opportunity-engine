"""Turn one raw item into observations, keeping only claims quoted from the source."""

import logging
import re
import uuid
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import exists, func, select, update
from sqlalchemy.orm import Session

from app.llm.gateway import BudgetExceeded
from app.models import LlmCall, Observation, RawItem, Run, Task
from app.orchestration.queue import enqueue

logger = logging.getLogger(__name__)

EXTRACT = "extract_item"
EXTRACT_TIMEOUT_S = 120
PROMPT_VERSION = "observation_extractor_v4"
PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
DEFAULT_LIMIT = 25
MAX_CONTENT_CHARS = 6000

ObservationType = Literal[
    "new_capability",
    "price_change",
    "behavior_change",
    "growing_trend",
    "new_product",
    "business_model",
    "customer_pain",
    "manual_work",
    "regulatory_change",
    "distribution_change",
    "successful_business",
    "viral_format",
    "new_platform",
    "market_shift",
    "unexpected_behavior",
    "other",
]


class ObservationDraft(BaseModel):
    title: str
    summary: str
    observation_type: ObservationType
    topics: list[str] = Field(default_factory=list, max_length=6)
    why_interesting: str
    novelty_score: int = Field(ge=0, le=10)
    commercial_signal_score: int = Field(ge=0, le=10)
    change_score: int = Field(ge=0, le=10)
    weirdness_score: int = Field(ge=0, le=10)
    confidence_score: int = Field(ge=0, le=10)
    evidence_quote: str


class Extraction(BaseModel):
    observations: list[ObservationDraft] = Field(default_factory=list, max_length=3)


@cache
def load_prompt(version: str) -> str:
    """Prompts live in files; the filename is the version recorded on every call."""
    return (PROMPTS / f"{version}.md").read_text()


def plan_extracting(session: Session, run: Run) -> None:
    """Queue the backlog: items with no successful extraction for this prompt version."""
    params = run.params or {}
    limit = params.get("extract_limit", DEFAULT_LIMIT)
    version = params.get("prompt_version", PROMPT_VERSION)
    already = exists().where(Task.key == func.concat("extract:", RawItem.id, f":{version}"))
    items = session.scalars(
        select(RawItem.id).where(~already).order_by(RawItem.fetched_at.desc()).limit(limit)
    )
    for item_id in items:
        enqueue(
            session,
            run,
            kind=EXTRACT,
            key=f"extract:{item_id}:{version}",
            input={"raw_item_id": str(item_id)},
            timeout_s=EXTRACT_TIMEOUT_S,
        )


# Typographic variants a model may "helpfully" substitute for the characters in the text.
PUNCTUATION = str.maketrans(
    {
        "\u2019": "'",
        "\u2018": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
)


def normalize(text: str) -> str:
    """Compare on words and numbers; punctuation style is not evidence, digits are."""
    folded = (text or "").translate(PUNCTUATION)
    return re.sub(r"\s+", " ", folded).strip(" .,;:!?").casefold()


def is_grounded(item: RawItem, draft: ObservationDraft) -> bool:
    """The quote must really appear in the item; otherwise the claim is invented."""
    quote = normalize(draft.evidence_quote)
    return bool(quote) and quote in normalize(f"{item.title} {item.content}")


def messages_for(item: RawItem, *, prompt_version: str = PROMPT_VERSION) -> list[dict]:
    body = (item.content or "")[:MAX_CONTENT_CHARS]
    return [
        {"role": "system", "content": load_prompt(prompt_version)},
        {
            "role": "user",
            "content": f"Source: {item.url}\nTitle: {item.title}\n\n{body}",
        },
    ]


def extract_handler(gateway, *, model: str):
    """Bind the gateway and the routed model the worker uses for this purpose."""

    async def handle(session: Session, task: Task) -> dict:
        item = session.get(RawItem, uuid.UUID(task.input["raw_item_id"]))
        run = session.get(Run, task.run_id)
        version = (run.params or {}).get("prompt_version", PROMPT_VERSION)
        try:
            extraction = await gateway.complete(
                session,
                run=run,
                step_key=f"{task.key}:call",
                purpose="extract",
                prompt_version=version,
                messages=messages_for(item, prompt_version=version),
                schema=Extraction,
                model=model,
                task_id=task.id,
            )
        except BudgetExceeded:
            logger.warning("Budget exhausted run=%s; leaving items for the next run", run.key)
            session.execute(
                update(Task)
                .where(Task.run_id == run.id, Task.kind == EXTRACT, Task.status == "pending")
                .values(status="cancelled", last_error="budget_exhausted", finished_at=func.now())
                .execution_options(synchronize_session=False)
            )
            return {"observations": 0, "skipped": "budget_exhausted"}

        call_id = session.scalar(select(LlmCall.id).where(LlmCall.step_key == f"{task.key}:call"))
        kept = 0
        for draft in extraction.observations:
            if not is_grounded(item, draft):
                continue
            session.add(
                Observation(
                    raw_item_id=item.id,
                    source_id=item.source_id,
                    source_url=item.url,
                    observed_at=item.published_at or datetime.now(UTC),
                    prompt_version=version,
                    llm_call_id=call_id,
                    ordinal=kept,
                    **draft.model_dump(),
                )
            )
            kept += 1
        item.processing_status = "processed"
        return {"observations": kept, "ungrounded": len(extraction.observations) - kept}

    return handle
