import uuid
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import RawItem, Source


def test_inbox_shell_and_unavailable_database():
    app = create_app(Settings(_env_file=None))
    session = MagicMock()
    session.execute.side_effect = OperationalError("secret", {}, Exception("password"))
    session.scalar.side_effect = session.execute.side_effect
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        assert "Your discovery inbox" in client.get("/posts").text
        home = client.get("/", follow_redirects=False)
        assert home.status_code == 307 and home.headers["location"] == "/opportunities"
        assert client.get("/static/inbox.js").status_code == 200
        for path in ["/api/sources", "/api/items", f"/api/items/{uuid.uuid4()}"]:
            response = client.get(path)
            assert response.status_code == 503
            assert "secret" not in response.text
        assert client.get("/api/items?page=0").status_code == 422
        assert client.get("/api/items?page_size=101").status_code == 422
        assert client.get("/api/items?source=invalid").status_code == 422


@pytest.mark.integration
def test_inbox_search_filter_pagination_and_details(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        a = Source(
            name="Alpha",
            source_type="news",
            base_url="https://example.com",
            collection_method="rss",
        )
        b = Source(
            name="Beta", source_type="news", base_url="https://example.org", collection_method="rss"
        )
        session.add_all([a, b])
        session.flush()
        items = [
            RawItem(
                source_id=src.id,
                title=title,
                content=body,
                url=f"https://example.com/{i}",
                content_hash=str(i) * 64,
            )
            for i, (src, title, body) in enumerate(
                [
                    (a, "100% useful", "first body"),
                    (a, "Other story", "needle in body"),
                    (b, "<script>alert(1)</script>", "third body"),
                ]
            )
        ]
        session.add_all(items)
        session.commit()
        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        with TestClient(app) as client:
            sources = client.get("/api/sources").json()
            assert [(s["name"], s["count"]) for s in sources] == [("Alpha", 2), ("Beta", 1)]
            result = client.get("/api/items?page_size=2").json()
            assert result["total"] == 3 and len(result["items"]) == 2
            second = client.get("/api/items?page_size=2&page=2").json()
            assert len(second["items"]) == 1
            assert not {i["id"] for i in result["items"]} & {i["id"] for i in second["items"]}
            assert client.get(f"/api/items?source={a.id}").json()["total"] == 2
            assert client.get("/api/items", params={"q": "%"}).json()["total"] == 1
            assert client.get("/api/items?q=NEEDLE").json()["total"] == 1
            assert client.get("/api/items?q=absent").json()["total"] == 0
            detail = client.get(f"/api/items/{items[2].id}").json()
            assert detail["content"] == "third body"
            assert detail["title"] == "<script>alert(1)</script>"
            assert client.get(f"/api/items/{uuid.uuid4()}").status_code == 404


@pytest.mark.integration
def test_source_settings_persist_and_keep_evidence(migrated_database):
    from app.services.ingestion import get_source, seed_sources

    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        source = get_source(session, "hn")
        source_id = source.id
        session.add(
            RawItem(
                source_id=source_id,
                title="Saved",
                content="Evidence",
                url="https://example.com/saved",
                content_hash="f" * 64,
            )
        )
        session.commit()
        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        headers = {"X-Requested-With": "OpportunityEngine"}
        path = f"/api/sources/{source_id}"
        with TestClient(app) as client:
            assert client.patch(path, json={"enabled": False}).status_code == 403
            for body in [
                {},
                {"enabled": "false"},
                {"enabled": False, "base_url": "https://bad.example"},
            ]:
                assert client.patch(path, json=body, headers=headers).status_code == 422
            assert (
                client.patch(
                    f"/api/sources/{uuid.uuid4()}", json={"enabled": False}, headers=headers
                ).status_code
                == 404
            )
            assert client.patch(path, json={"enabled": False}, headers=headers).json() == {
                "enabled": False
            }
            session.expire_all()
            assert not get_source(session, "hn").enabled
            seed_sources(session)
            assert not get_source(session, "hn").enabled
            saved = next(s for s in client.get("/api/sources").json() if s["id"] == str(source_id))
            assert saved["enabled"] is False and saved["count"] == 1
            assert saved["last_checked_at"] is None
            assert client.get(f"/api/items?source={source_id}").json()["total"] == 1
            assert client.patch(path, json={"enabled": True}, headers=headers).status_code == 200
            session.expire_all()
            assert get_source(session, "hn").enabled


def test_source_settings_database_error_rolls_back():
    app = create_app(Settings(_env_file=None))
    session = MagicMock()
    session.commit.side_effect = OperationalError("secret", {}, Exception("password"))
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as client:
        response = client.patch(
            f"/api/sources/{uuid.uuid4()}",
            json={"enabled": False},
            headers={"X-Requested-With": "OpportunityEngine"},
        )
        assert response.status_code == 503
        assert "secret" not in response.text and "password" not in response.text
        session.rollback.assert_called_once()
