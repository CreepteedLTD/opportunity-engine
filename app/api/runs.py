import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings, profile_params
from app.database import get_session
from app.models import Run, Task
from app.orchestration.daily import DAILY
from app.orchestration.queue import start_run

router = APIRouter(prefix="/api", tags=["runs"])
DB = Annotated[Session, Depends(get_session)]


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: str = Field(default="US", pattern=r"^[A-Za-z]{2}$")
    limit: int = Field(default=10, ge=1, le=50, strict=True)


class TaskView(BaseModel):
    id: uuid.UUID
    kind: str
    key: str
    status: str
    attempts: int
    max_attempts: int
    run_after: datetime
    last_error: str | None
    output: dict | None
    finished_at: datetime | None


class RunView(BaseModel):
    id: uuid.UUID
    workflow: str
    key: str
    stage: str | None
    status: str
    created_at: datetime
    finished_at: datetime | None
    tasks: dict[str, int]


class RunDetail(RunView):
    tasks: list[TaskView]


def application_request(x_requested_with: Annotated[str | None, Header()] = None) -> None:
    if x_requested_with != "OpportunityEngine":
        raise HTTPException(403, "A same-origin application request is required.")


@router.post("/runs", status_code=201, dependencies=[Depends(application_request)])
def start(body: RunRequest, session: DB) -> RunView:
    """Queue a run for the worker; collection itself happens in the background."""
    try:
        run = start_run(
            session,
            workflow="manual",
            key=f"manual:{uuid.uuid4()}",
            stage=DAILY[0].name,
        )
        settings = Settings()
        run.params = {
            "country": body.country.upper(),
            "limit": body.limit,
            "extract_limit": settings.extract_limit_per_run,
            "investigate_limit": settings.investigate_limit_per_run,
            **profile_params(settings),
        }
        run.budget_usd = Decimal(str(settings.run_budget_usd()))
        DAILY[0].plan(session, run)
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(503, "Run storage is temporarily unavailable.") from None
    return RunView(**run_fields(run), tasks=counts(session, run.id))


@router.get("/runs")
def recent(session: DB) -> list[RunView]:
    try:
        runs = list(session.scalars(select(Run).order_by(Run.created_at.desc()).limit(30)))
        return [RunView(**run_fields(run), tasks=counts(session, run.id)) for run in runs]
    except SQLAlchemyError:
        raise HTTPException(503, "Run history is temporarily unavailable.") from None


@router.get("/runs/{run_id}")
def detail(run_id: uuid.UUID, session: DB) -> RunDetail:
    try:
        run = session.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "No such run.")
        tasks = session.scalars(select(Task).where(Task.run_id == run.id).order_by(Task.created_at))
        return RunDetail(
            **run_fields(run),
            tasks=[TaskView.model_validate(t, from_attributes=True) for t in tasks],
        )
    except SQLAlchemyError:
        raise HTTPException(503, "Run history is temporarily unavailable.") from None


@router.post("/tasks/{task_id}/retry", dependencies=[Depends(application_request)])
def retry(task_id: uuid.UUID, session: DB) -> TaskView:
    """Put a buried task back in the queue after its cause was fixed."""
    try:
        task = session.get(Task, task_id)
        if task is None:
            raise HTTPException(404, "No such task.")
        if task.status != "dead":
            raise HTTPException(409, "Only a dead task can be retried.")
        task.status, task.attempts, task.finished_at = "pending", 0, None
        task.run_after = datetime.now(task.run_after.tzinfo)
        session.commit()
        return TaskView.model_validate(task, from_attributes=True)
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(503, "Run storage is temporarily unavailable.") from None


def run_fields(run: Run) -> dict:
    return dict(
        id=run.id,
        workflow=run.workflow,
        key=run.key,
        stage=run.stage,
        status=run.status,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


def counts(session: Session, run_id: uuid.UUID) -> dict[str, int]:
    rows = session.execute(
        select(Task.status, func.count()).where(Task.run_id == run_id).group_by(Task.status)
    )
    return {status: total for status, total in rows}
