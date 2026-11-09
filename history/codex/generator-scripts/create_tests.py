exec(open('work/create_project.py').read().split("for name in")[0])
write('tests/test_foundation.py','''
import json
import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.config import Settings
from app.database import get_session
from app.logging import JsonFormatter
from app.main import create_app


def test_configuration(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    settings = Settings(_env_file=None)
    assert settings.log_level == "WARNING"
    assert "opportunity@" not in repr(settings)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite:///test.db")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, db_connect_timeout=0)


def test_health_and_readiness():
    app = create_app(Settings(_env_file=None, environment="test"))
    session = MagicMock()
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        session.execute.assert_not_called()
        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
        session.execute.side_effect = OperationalError("secret SQL", {}, Exception("password"))
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Database unavailable"}
        assert client.get("/health").status_code == 200
        assert client.get("/openapi.json").status_code == 200


def test_json_logging():
    record = logging.LogRecord("app", logging.INFO, "", 0, "API %s", ("started",), None)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "API started"
    assert payload["level"] == "INFO"
    assert payload["timestamp"].endswith("+00:00")
''')
write('tests/test_database.py','''
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Observation, RawItem, Source, SourceQuery

pytestmark = pytest.mark.integration


@pytest.fixture
def migrated_database():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    engine = create_engine(url)
    schema = "test_" + uuid.uuid4().hex
    with engine.connect() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(text(f'SET search_path TO "{schema}"'))
        connection.commit()
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.attributes["connection"] = connection
        try:
            command.upgrade(config, "head")
            connection.commit()
            yield connection, config
        finally:
            connection.rollback()
            connection.execute(text('SET search_path TO public'))
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            connection.commit()
    engine.dispose()


def source(session, name="Hacker News"):
    item = Source(name=name, source_type="developer", base_url="https://news.ycombinator.com",
                  collection_method="api")
    session.add(item)
    session.flush()
    return item


def raw(source_id, **changes):
    values = dict(source_id=source_id, external_id="123", url="https://example.com/1",
                  title="Evidence", content="Raw evidence", content_hash="a" * 64,
                  metadata_={"score": 5})
    values.update(changes)
    return RawItem(**values)


def test_migration_roundtrip_and_drift(migrated_database):
    connection, config = migrated_database
    assert set(inspect(connection).get_table_names()) == {
        "alembic_version", "sources", "source_queries", "raw_items", "observations"
    }
    command.check(config)
    connection.commit()
    command.downgrade(config, "base")
    assert inspect(connection).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    command.check(config)


def test_evidence_persistence(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        query = SourceQuery(source_id=src.id, name="Show HN", query="show", query_family="new_product")
        session.add(query)
        session.flush()
        item = raw(src.id, source_query_id=query.id)
        session.add(item)
        session.flush()
        observation = Observation(
            raw_item_id=item.id, source_id=src.id, title="Change", summary="New capability",
            observation_type="new_capability", topics=["AI"], why_interesting="Cheaper",
            novelty_score=7, commercial_signal_score=4, change_score=8,
            weirdness_score=3, confidence_score=6, source_url=item.url,
            observed_at=datetime.now(UTC),
        )
        session.add(observation)
        session.commit()
        session.expire_all()
        assert session.get(RawItem, item.id).metadata_ == {"score": 5}
        assert session.get(Observation, observation.id).topics == ["AI"]
        assert src.created_at.tzinfo is not None
        assert query.runs == 0
        assert item.processing_status == "pending"


@pytest.mark.parametrize("changes", [
    {"url": "https://example.com/2", "content_hash": "b" * 64},
    {"external_id": "456", "content_hash": "b" * 64},
    {"external_id": "456", "url": "https://example.com/2"},
])
def test_exact_duplicate_constraints(migrated_database, changes):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        session.add(raw(src.id))
        session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(raw(src.id, **changes))
            session.flush()


def test_query_source_consistency_and_score_bounds(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        first = source(session)
        second = source(session, "Other")
        query = SourceQuery(source_id=first.id, name="query", query="text", query_family="pain")
        session.add(query)
        session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(raw(second.id, source_query_id=query.id))
            session.flush()
        with pytest.raises(IntegrityError), session.begin_nested():
            first.quality_score = 11
            session.flush()


def test_missing_evidence_rejected(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        src = source(session)
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(Observation(
                raw_item_id=uuid.uuid4(), source_id=src.id, title="Unsupported",
                summary="No evidence", observation_type="other", why_interesting="Unknown",
                novelty_score=1, commercial_signal_score=1, change_score=1, weirdness_score=1,
                confidence_score=1, source_url="https://example.com", observed_at=datetime.now(UTC),
            ))
            session.flush()
''')
