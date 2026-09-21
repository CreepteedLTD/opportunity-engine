from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import Settings


def build_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_timeout=5,
        connect_args={
            "connect_timeout": settings.db_connect_timeout,
            "options": "-c statement_timeout=5000",
        },
        hide_parameters=True,
    )


def get_session(request: Request) -> Iterator[Session]:
    # Callers explicitly commit writes; closing rolls back unfinished transactions.
    with request.app.state.session_factory() as session:
        yield session
