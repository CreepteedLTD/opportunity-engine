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
