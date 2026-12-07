"""The worker process: schedule the due run, drain the queue, advance what finished."""

import asyncio
import logging
import os
import signal
import socket
from decimal import Decimal

import anthropic
import httpx
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings, profile_params
from app.database import build_engine
from app.llm.gateway import Gateway
from app.llm.provider import AnthropicProvider, OpenAICompatible
from app.logging import configure_logging
from app.models import Run
from app.orchestration.daily import CHECKING, DAILY, RESEARCH, build_handlers
from app.orchestration.worker import execute_one
from app.orchestration.workflow import advance, schedule_run
from app.search.gateway import search_gateway_for

logger = logging.getLogger(__name__)
WORKFLOWS = {"daily": DAILY, "manual": DAILY, "research": RESEARCH, "check": CHECKING}
IDLE_SECONDS = 5


def owner_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_params(settings: Settings) -> dict:
    return {
        "country": settings.collection_country,
        "limit": settings.collection_limit,
        "extract_limit": settings.extract_limit_per_run,
        "investigate_limit": settings.investigate_limit_per_run,
        "generate_limit": settings.generate_limit_per_run,
        "research_limit": settings.research_limit_per_run,
        **profile_params(settings),
    }


def gateway_for(settings: Settings, client, purpose: str = "extract") -> tuple[Gateway, str]:
    """Route a purpose to a provider; the model name never appears in the code."""
    provider_name, model = settings.route(purpose)
    if provider_name == "anthropic":
        key = settings.anthropic_api_key
        provider = AnthropicProvider(
            anthropic.AsyncAnthropic(api_key=key.get_secret_value() if key else None)
        )
    elif provider_name == "openrouter":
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
    return gateway, model


def advance_active(engine: Engine) -> None:
    """Give every unfinished run a chance to move on, including ones we did not touch.

    Runs of other workflows, such as eval runs, are none of this worker's business.
    """
    with Session(engine) as session:
        runs = list(
            session.scalars(select(Run).where(Run.status == "running", Run.workflow.in_(WORKFLOWS)))
        )
        for run in runs:
            advance(session, run, WORKFLOWS[run.workflow])


async def cycle(
    engine: Engine,
    *,
    handlers: dict,
    owner: str,
    interval_hours: int,
    params: dict | None = None,
    budget_usd: float = 0,
) -> bool:
    """One pass: start the due run, work the queue empty, advance runs. True if it worked."""
    with Session(engine) as session:
        schedule_run(
            session,
            workflow="daily",
            stages=DAILY,
            interval_hours=interval_hours,
            params=params,
            budget_usd=budget_usd,
        )
    worked = False
    while await execute_one(engine, owner=owner, handlers=handlers) is not None:
        worked = True
        advance_active(engine)
    advance_active(engine)
    return worked


async def serve(settings: Settings) -> None:
    engine = build_engine(settings)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    owner = owner_name()
    logger.info("Worker started owner=%s", owner)
    try:
        async with httpx.AsyncClient(
            timeout=10, max_redirects=5, headers={"User-Agent": "OpportunityEngine/0.1"}
        ) as client:
            handlers = build_handlers(
                client,
                *gateway_for(settings, client),
                generate=gateway_for(settings, client, "generate"),
                search=search_gateway_for(settings, client),
                research=gateway_for(settings, client, "research"),
            )
            while not stop.is_set():
                try:
                    await cycle(
                        engine,
                        handlers=handlers,
                        owner=owner,
                        interval_hours=settings.collection_interval_hours,
                        params=run_params(settings),
                        budget_usd=settings.run_budget_usd(),
                    )
                except Exception as exc:
                    logger.error("Cycle failed error_type=%s", type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=IDLE_SECONDS)
                except TimeoutError:
                    pass
    finally:
        engine.dispose()
        logger.info("Worker stopped owner=%s", owner)


def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
