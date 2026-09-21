import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.inbox import DB
from app.collectors.base import CollectionContext
from app.models import CollectionRun
from app.services.collection_runs import CollectionBusy, execute_run, run_view
from app.sources.catalog import CATALOG, implemented_discovery_keys

router = APIRouter(prefix="/api", tags=["collection"])


class CollectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[str] = Field(
        default_factory=implemented_discovery_keys, min_length=1, max_length=12
    )
    country: str = Field(default="US", pattern=r"^[A-Za-z]{2}$")
    limit: int = Field(default=10, ge=1, le=50, strict=True)

    @model_validator(mode="after")
    def discovery_only(self):
        if len(set(self.sources)) != len(self.sources):
            raise ValueError("Choose each source once")
        for key in self.sources:
            source = CATALOG.get(key)
            if (
                source is None
                or source.purpose != "discovery"
                or source.availability != "implemented"
            ):
                raise ValueError("Only implemented discovery sources can be collected here")
        return self


@router.post("/collection-runs")
def collect(
    request: Request, body: CollectRequest, x_requested_with: Annotated[str | None, Header()] = None
):
    if x_requested_with != "OpportunityEngine":
        raise HTTPException(403, "A same-origin application request is required.")
    now = datetime.now(UTC)
    context = CollectionContext(
        since=now - timedelta(hours=48), until=now, country=body.country, max_results=body.limit
    )
    try:
        with request.app.state.engine.connect() as connection:
            return asyncio.run(execute_run(connection, body.sources, context))
    except CollectionBusy:
        raise HTTPException(409, "A collection is already running. Check run history.") from None
    except SQLAlchemyError:
        raise HTTPException(
            503, "Collection storage is temporarily unavailable. Check run history before retrying."
        ) from None


@router.get("/collection-runs")
def runs(session: DB):
    try:
        return [
            run_view(run)
            for run in session.scalars(
                select(CollectionRun).order_by(CollectionRun.started_at.desc()).limit(30)
            )
        ]
    except SQLAlchemyError:
        raise HTTPException(503, "Run history is temporarily unavailable.") from None
