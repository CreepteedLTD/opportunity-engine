"""Every model call goes through here: budget first, cache before that, cost recorded after."""

import logging
import uuid
from decimal import Decimal

from pydantic import BaseModel, ValidationError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import LlmCall, Run

logger = logging.getLogger(__name__)
REPAIR = (
    "Your previous reply did not match the required JSON schema ({error}). "
    "Reply again with JSON only.\n\nPrevious reply:\n{text}"
)


class BudgetExceeded(Exception):
    """The run has spent its allowance; leave the work for a later run."""


class UnusableReply(Exception):
    """The model could not produce valid output; retrying will not help."""


class Gateway:
    def __init__(
        self,
        provider,
        *,
        prices: dict[str, tuple[float, float]] | None = None,
        estimate_usd: Decimal = Decimal("0.01"),
    ):
        self.provider = provider
        self.prices = prices or {}
        self.estimate_usd = estimate_usd

    async def complete(
        self,
        session: Session,
        *,
        run: Run,
        step_key: str,
        purpose: str,
        prompt_version: str,
        messages: list[dict],
        schema: type[BaseModel],
        model: str = "",
        task_id=None,
    ) -> BaseModel:
        cached = session.scalar(
            select(LlmCall).where(LlmCall.step_key == step_key, LlmCall.status == "succeeded")
        )
        if cached is not None:
            return schema.model_validate(cached.output)

        attempt_messages = list(messages)
        error = None
        for attempt in (1, 2):
            self._reserve(session, run)
            reply = await self.provider.complete(
                model=model, messages=attempt_messages, schema=schema
            )
            cost = self._cost(reply)
            self._settle(session, run, cost)
            try:
                parsed = schema.model_validate_json(reply.text)
            except ValidationError as invalid:
                error = str(invalid).splitlines()[0]
                self._record(
                    session,
                    run,
                    task_id,
                    f"{step_key}#invalid{attempt}",
                    purpose,
                    prompt_version,
                    reply,
                    cost,
                    status="invalid",
                    error=error,
                )
                attempt_messages = [
                    *messages,
                    {"role": "user", "content": REPAIR.format(error=error, text=reply.text)},
                ]
                continue
            self._record(
                session,
                run,
                task_id,
                step_key,
                purpose,
                prompt_version,
                reply,
                cost,
                status="succeeded",
                output=parsed.model_dump(mode="json"),
            )
            return parsed
        raise UnusableReply(f"{purpose}: {error}")

    def _reserve(self, session: Session, run: Run) -> None:
        """Hold the estimated cost before calling, so parallel tasks cannot overspend."""
        held = session.execute(
            update(Run)
            .where(Run.id == run.id, Run.spent_usd + self.estimate_usd <= Run.budget_usd)
            .values(spent_usd=Run.spent_usd + self.estimate_usd)
            .execution_options(synchronize_session=False)
        ).rowcount
        session.commit()
        if held != 1:
            raise BudgetExceeded(f"run {run.key} is out of budget")

    def _settle(self, session: Session, run: Run, cost: Decimal) -> None:
        session.execute(
            update(Run)
            .where(Run.id == run.id)
            .values(spent_usd=Run.spent_usd - self.estimate_usd + cost)
            .execution_options(synchronize_session=False)
        )
        session.commit()

    def _cost(self, reply) -> Decimal:
        if reply.cost_usd is not None:
            return Decimal(str(reply.cost_usd))
        per_million = self.prices.get(reply.model)
        if per_million is None:
            return Decimal("0")
        prompt, completion = per_million
        return Decimal(str(reply.tokens_in * prompt + reply.tokens_out * completion)) / 1_000_000

    def _record(
        self,
        session,
        run,
        task_id,
        step_key,
        purpose,
        prompt_version,
        reply,
        cost,
        *,
        status,
        output=None,
        error=None,
    ) -> None:
        values = dict(
            run_id=run.id,
            task_id=task_id,
            step_key=step_key,
            purpose=purpose,
            prompt_version=prompt_version,
            provider=reply.provider,
            model=reply.model,
            output=output,
            tokens_in=reply.tokens_in,
            tokens_out=reply.tokens_out,
            cost_usd=cost,
            latency_ms=reply.latency_ms,
            status=status,
            error=error,
        )
        session.execute(
            pg_insert(LlmCall)
            .values(id=uuid.uuid4(), **values)
            .on_conflict_do_update(index_elements=[LlmCall.step_key], set_=values)
        )
        session.commit()
