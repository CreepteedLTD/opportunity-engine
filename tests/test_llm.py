import asyncio
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.llm.gateway import BudgetExceeded, Gateway, UnusableReply
from app.llm.provider import Reply
from app.models import LlmCall
from app.orchestration.queue import start_run


class Answer(BaseModel):
    verdict: str
    score: int


class FakeProvider:
    """Replays prepared replies and remembers what it was asked."""

    def __init__(self, *replies: Reply):
        self.replies = list(replies)
        self.calls = []

    async def complete(self, *, model, messages, schema, max_tokens=None):
        self.calls.append(messages)
        return self.replies.pop(0)


def reply(text, *, tokens_in=1000, tokens_out=100, cost=None, model="fake/model"):
    return Reply(
        text=text,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost,
        model=model,
        latency_ms=12,
    )


def a_run(session, budget="1.00"):
    run = start_run(session, workflow="daily", key=f"daily:{budget}:{id(session)}")
    run.budget_usd = Decimal(budget)
    session.commit()
    return run


def ask(gateway, session, run, step_key="extract:1:v1"):
    return asyncio.run(
        gateway.complete(
            session,
            run=run,
            step_key=step_key,
            purpose="extract",
            prompt_version="observation_extractor_v1",
            messages=[{"role": "user", "content": "anything"}],
            schema=Answer,
        )
    )


@pytest.mark.integration
def test_reply_is_validated_and_the_call_is_recorded(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply('{"verdict": "interesting", "score": 7}', cost=0.0012))
    with Session(connection) as session:
        run = a_run(session)

        answer = ask(Gateway(provider), session, run)

        assert answer == Answer(verdict="interesting", score=7)
        call = session.scalar(select(LlmCall))
        assert call.step_key == "extract:1:v1"
        assert call.prompt_version == "observation_extractor_v1"
        assert call.tokens_in == 1000 and call.tokens_out == 100
        assert call.status == "succeeded"
        assert float(call.cost_usd) == pytest.approx(0.0012)


@pytest.mark.integration
def test_a_repeated_step_reuses_the_stored_reply(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply('{"verdict": "interesting", "score": 7}'))
    with Session(connection) as session:
        run = a_run(session)
        gateway = Gateway(provider)

        first = ask(gateway, session, run)
        second = ask(gateway, session, run)

        assert first == second
        assert len(provider.calls) == 1
        assert len(list(session.scalars(select(LlmCall)))) == 1


@pytest.mark.integration
def test_invalid_output_is_repaired_once(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply("not json at all"), reply('{"verdict": "weak", "score": 2}'))
    with Session(connection) as session:
        run = a_run(session)

        answer = ask(Gateway(provider), session, run)

        assert answer.verdict == "weak"
        assert len(provider.calls) == 2
        assert "not json at all" in str(provider.calls[1])
        states = sorted(session.scalars(select(LlmCall.status)))
        assert states == ["invalid", "succeeded"]


@pytest.mark.integration
def test_a_second_invalid_reply_is_a_permanent_failure(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply("nonsense"), reply("still nonsense"))
    with Session(connection) as session:
        run = a_run(session)

        with pytest.raises(UnusableReply):
            ask(Gateway(provider), session, run)

        assert len(provider.calls) == 2


@pytest.mark.integration
def test_the_run_budget_stops_the_call_before_it_is_made(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply('{"verdict": "x", "score": 1}'))
    with Session(connection) as session:
        run = a_run(session, budget="0.00")

        with pytest.raises(BudgetExceeded):
            ask(Gateway(provider), session, run)

        assert provider.calls == []
        assert session.scalar(select(LlmCall)) is None


@pytest.mark.integration
def test_spend_is_corrected_to_what_the_call_really_cost(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply('{"verdict": "x", "score": 1}', cost=0.002))
    with Session(connection) as session:
        run = a_run(session)

        ask(Gateway(provider, estimate_usd=Decimal("0.05")), session, run)

        session.refresh(run)
        assert float(run.spent_usd) == pytest.approx(0.002)


@pytest.mark.integration
def test_local_models_are_free_and_priced_models_are_counted(migrated_database):
    connection, _ = migrated_database
    local = FakeProvider(reply('{"verdict": "x", "score": 1}', model="ollama/qwen"))
    priced = FakeProvider(
        reply(
            '{"verdict": "x", "score": 1}',
            model="cheap/model",
            tokens_in=2_000_000,
            tokens_out=1_000_000,
        )
    )
    prices = {"cheap/model": (0.10, 0.30)}
    with Session(connection) as session:
        run = a_run(session)

        ask(Gateway(local, prices=prices), session, run, step_key="extract:local:v1")
        ask(Gateway(priced, prices=prices), session, run, step_key="extract:priced:v1")

        costs = {c.model: float(c.cost_usd) for c in session.scalars(select(LlmCall))}
        assert costs["ollama/qwen"] == 0.0
        assert costs["cheap/model"] == pytest.approx(0.5)


def test_routes_are_configuration_not_code():
    settings = Settings(_env_file=None, llm_route_extract="openrouter:vendor/cheap-model")
    assert settings.route("extract") == ("openrouter", "vendor/cheap-model")
    assert Settings(_env_file=None).route("extract")[0] == "ollama"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_route_extract="gpu-under-my-desk:model")


def test_each_scheduled_run_gets_a_share_of_the_daily_budget():
    settings = Settings(_env_file=None, daily_llm_budget_usd=1.0, collection_interval_hours=6)
    assert settings.run_budget_usd() == 0.25
