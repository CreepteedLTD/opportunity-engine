from pathlib import Path
p=Path('outputs/opportunity-engine')
def write(name, text):
 f=p/name; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(text.lstrip('\n'))
for name in ['api','collectors','discovery','llm','models','orchestration','research','scoring','services','sources','jobs']:
 write(f'app/{name}/__init__.py','"""'+name.capitalize()+' package; later-phase behavior is not implemented."""\n')
write('app/__init__.py','')
write('pyproject.toml','''
[project]
name = "opportunity-engine"
version = "0.1.0"
description = "Evidence-backed opportunity discovery — Phase 1 foundation"
requires-python = ">=3.12,<3.13"
dependencies = [
  "fastapi>=0.115,<1", "uvicorn[standard]>=0.30,<1",
  "SQLAlchemy>=2.0,<2.1", "alembic>=1.14,<2",
  "psycopg[binary]>=3.2,<4", "pydantic>=2.10,<3", "pydantic-settings>=2.7,<3",
]
[dependency-groups]
dev = ["pytest>=8,<10", "httpx>=0.28,<1", "ruff>=0.11,<1"]
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
[tool.hatch.build.targets.wheel]
packages = ["app"]
[tool.pytest.ini_options]
testpaths = ["tests"]
markers = ["integration: requires a dedicated PostgreSQL test database"]
[tool.ruff]
target-version = "py312"
line-length = 100
[tool.ruff.lint]
select = ["E", "F", "I", "UP"]
''')
write('.python-version','3.12\n')
write('.gitignore','.env\n.venv/\n__pycache__/\n*.py[cod]\n.pytest_cache/\n.ruff_cache/\n*.egg-info/\n.DS_Store\n')
write('.dockerignore','.git\n.venv\n.env\n**/__pycache__\n.pytest_cache\n.ruff_cache\n')
write('.env.example','''
APP_NAME=Opportunity Discovery System
ENVIRONMENT=development
LOG_LEVEL=INFO
# Local development credentials only. Change before deployment.
POSTGRES_USER=opportunity
POSTGRES_PASSWORD=opportunity
POSTGRES_DB=opportunity
POSTGRES_PORT=5432
API_PORT=8000
DATABASE_URL=postgresql+psycopg://opportunity:opportunity@localhost:5432/opportunity
DB_CONNECT_TIMEOUT=3
''')
write('app/config.py','''
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Opportunity Discovery System"
    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://opportunity:opportunity@localhost:5432/opportunity"
    )
    db_connect_timeout: int = Field(default=3, ge=1, le=30)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if url.drivername != "postgresql+psycopg" or not url.database or not url.host:
                raise ValueError
        except Exception:
            raise ValueError("DATABASE_URL must be a postgresql+psycopg URL with host and database") from None
        return value
''')
write('app/logging.py','''
import json
import logging
import logging.config
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Do not serialize arbitrary extras or exception text, which can contain credentials/SQL.
        payload = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    logging.config.dictConfig({
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": JsonFormatter}},
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
        "root": {"handlers": ["console"], "level": level},
        "loggers": {
            "uvicorn": {"handlers": ["console"], "level": level, "propagate": False},
            "uvicorn.error": {"level": level},
            "uvicorn.access": {"handlers": [], "propagate": False},
        },
    })
''')
write('app/database.py','''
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
        connect_args={"connect_timeout": settings.db_connect_timeout,
                      "options": "-c statement_timeout=5000"},
        hide_parameters=True,
    )


def get_session(request: Request) -> Iterator[Session]:
    # Callers explicitly commit writes; closing rolls back unfinished transactions.
    with request.app.state.session_factory() as session:
        yield session
''')
write('app/models/base.py','''
import uuid
from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


class IdentityMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
''')
write('app/models/core.py','''
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Float, ForeignKey, ForeignKeyConstraint,
    Integer, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdentityMixin, TimestampMixin


class Source(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("quality_score BETWEEN 0 AND 10", name="quality_score_range"),
        CheckConstraint("signal_score BETWEEN 0 AND 10", name="signal_score_range"),
    )
    name: Mapped[str] = mapped_column(String(200), unique=True)
    source_type: Mapped[str] = mapped_column(String(50))
    base_url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    collection_method: Mapped[str] = mapped_column(String(30))
    default_frequency: Mapped[str] = mapped_column(String(50), server_default="daily")
    topics: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    quality_score: Mapped[float | None] = mapped_column(Float)
    signal_score: Mapped[float | None] = mapped_column(Float)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceQuery(IdentityMixin, Base):
    __tablename__ = "source_queries"
    __table_args__ = (
        UniqueConstraint("id", "source_id"),
        CheckConstraint("weight >= 0", name="weight_nonnegative"),
        CheckConstraint(
            "runs >= 0 AND observations_generated >= 0 AND interesting_observations >= 0 "
            "AND opportunities_generated >= 0 AND positive_feedback_count >= 0 "
            "AND negative_feedback_count >= 0", name="counters_nonnegative"
        ),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    query: Mapped[str] = mapped_column(Text)
    query_family: Mapped[str] = mapped_column(String(80))
    topics: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    weight: Mapped[float] = mapped_column(Float, server_default="1")
    runs: Mapped[int] = mapped_column(Integer, server_default="0")
    observations_generated: Mapped[int] = mapped_column(Integer, server_default="0")
    interesting_observations: Mapped[int] = mapped_column(Integer, server_default="0")
    opportunities_generated: Mapped[int] = mapped_column(Integer, server_default="0")
    positive_feedback_count: Mapped[int] = mapped_column(Integer, server_default="0")
    negative_feedback_count: Mapped[int] = mapped_column(Integer, server_default="0")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RawItem(IdentityMixin, Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        UniqueConstraint("id", "source_id"),
        UniqueConstraint("source_id", "external_id"),
        UniqueConstraint("url"),
        UniqueConstraint("content_hash"),
        ForeignKeyConstraint(["source_query_id", "source_id"],
                             ["source_queries.id", "source_queries.source_id"]),
        CheckConstraint("length(content_hash) = 64", name="sha256_length"),
        CheckConstraint("processing_status IN ('pending', 'processing', 'processed', 'failed')",
                        name="processing_status_values"),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    source_query_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    external_id: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    processing_status: Mapped[str] = mapped_column(String(30), server_default="pending", index=True)


class Observation(IdentityMixin, Base):
    __tablename__ = "observations"
    __table_args__ = (
        ForeignKeyConstraint(["raw_item_id", "source_id"], ["raw_items.id", "raw_items.source_id"]),
        *(CheckConstraint(f"{name} BETWEEN 0 AND 10", name=f"{name}_range") for name in
          ["novelty_score", "commercial_signal_score", "change_score", "weirdness_score",
           "confidence_score"]),
    )
    raw_item_id: Mapped[uuid.UUID] = mapped_column(index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    observation_type: Mapped[str] = mapped_column(String(50), index=True)
    topics: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    why_interesting: Mapped[str] = mapped_column(Text)
    novelty_score: Mapped[float] = mapped_column(Float)
    commercial_signal_score: Mapped[float] = mapped_column(Float)
    change_score: Mapped[float] = mapped_column(Float)
    weirdness_score: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    evidence_quote: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
''')
write('app/models/__init__.py','''
from app.models.base import Base
from app.models.core import Observation, RawItem, Source, SourceQuery

__all__ = ["Base", "Observation", "RawItem", "Source", "SourceQuery"]
''')
write('app/api/health.py','''
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_session

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(HealthResponse):
    database: Literal["ok"] = "ok"


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse()


@router.get("/health/ready", response_model=ReadyResponse)
def ready(session: Session = Depends(get_session)) -> ReadyResponse:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("Database readiness check failed")
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return ReadyResponse()
''')
write('app/main.py','''
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from app.api.health import router
from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        configure_logging(settings.log_level)
        engine = build_engine(settings)
        application.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        logging.getLogger(__name__).info("API started")
        try:
            yield
        finally:
            engine.dispose()
            logging.getLogger(__name__).info("API stopped")

    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    application.include_router(router)
    return application


app = create_app()
''')
write('alembic.ini','''
[alembic]
script_location = %(here)s/migrations
prepend_sys_path = .
path_separator = os
''')
write('migrations/env.py','''
from alembic import context
from sqlalchemy import pool

from app.config import Settings
from app.database import build_engine
from app.models import Base

config = context.config
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(
        url=Settings().database_url.get_secret_value(), target_metadata=target_metadata,
        literal_binds=True, dialect_opts={"paramstyle": "named"}, compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    # Injected connections let tests isolate migration runs in a temporary schema.
    connection = config.attributes.get("connection")
    if connection is not None:
        run_with_connection(connection)
        return
    engine = build_engine(Settings())
    try:
        with engine.connect() as connection:
            run_with_connection(connection)
    finally:
        engine.dispose()


def run_with_connection(connection):
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
'''.replace('from sqlalchemy import pool\n',''))
write('migrations/script.py.mako','''
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade():
    ${upgrades if upgrades else "pass"}


def downgrade():
    ${downgrades if downgrades else "pass"}
''')
write('docker/Dockerfile','''
FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir uv==0.10.9
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY . .
RUN uv sync --frozen --no-dev && useradd --create-home appuser
ENV PATH="/app/.venv/bin:$PATH"
USER appuser
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM base AS test
USER root
RUN uv sync --frozen
USER appuser
CMD ["pytest", "-p", "no:cacheprovider"]
''')
write('docker-compose.yml','''
services:
  db:
    image: postgres:16-bookworm
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-opportunity}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-opportunity}
      POSTGRES_DB: ${POSTGRES_DB:-opportunity}
    ports:
      - "127.0.0.1:${POSTGRES_PORT:-5432}:5432"
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB"]
      interval: 5s
      timeout: 3s
      retries: 10
  migrate:
    build:
      context: .
      dockerfile: docker/Dockerfile
      target: base
    environment: &app_environment
      DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-opportunity}:${POSTGRES_PASSWORD:-opportunity}@db:5432/${POSTGRES_DB:-opportunity}
      ENVIRONMENT: ${ENVIRONMENT:-development}
      LOG_LEVEL: ${LOG_LEVEL:-INFO}
    command: ["alembic", "upgrade", "head"]
    depends_on:
      db:
        condition: service_healthy
  api:
    build:
      context: .
      dockerfile: docker/Dockerfile
      target: base
    environment: *app_environment
    ports:
      - "127.0.0.1:${API_PORT:-8000}:8000"
    depends_on:
      migrate:
        condition: service_completed_successfully
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/ready', timeout=10)"]
      interval: 15s
      timeout: 12s
      retries: 3
  test:
    profiles: ["test"]
    build:
      context: .
      dockerfile: docker/Dockerfile
      target: test
    environment:
      TEST_DATABASE_URL: postgresql+psycopg://${POSTGRES_USER:-opportunity}:${POSTGRES_PASSWORD:-opportunity}@db:5432/${POSTGRES_DB:-opportunity}
    depends_on:
      db:
        condition: service_healthy
volumes:
  postgres_data:
''')
write('scripts/README.md','Phase 1 uses uv, Alembic, and Docker Compose directly. Add pipeline scripts in later phases.\n')
