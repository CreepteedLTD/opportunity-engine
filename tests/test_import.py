import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import RawItem
from app.services.ingestion import seed_sources
from app.sources.catalog import implemented_discovery_keys

HEADERS = {"X-Requested-With": "OpportunityEngine"}


def post(n=1, **extra):
    return {
        "url": f"https://old.reddit.com/r/msp/comments/abc{n}/slug/",
        "title": f"Pax8 billing is a mess {n}",
        "content": f"We reconcile invoices by hand every month ({n}).",
        "subreddit": "msp",
        "comments": 4,
        "score": 10,
        **extra,
    }


@pytest.fixture
def client(migrated_database, monkeypatch):
    monkeypatch.setenv("PROFILE", "msp")
    connection, _ = migrated_database
    app = create_app(Settings(_env_file=None))
    session = Session(connection)
    seed_sources(session)
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as test_client:
        yield test_client, session
    session.close()


def send(test_client, items, headers=HEADERS):
    return test_client.post(
        "/api/import", json={"source": "msp-browser-reddit", "items": items}, headers=headers
    )


@pytest.mark.integration
def test_import_stores_items_and_skips_repeats(client):
    test_client, session = client
    first = send(test_client, [post(1), post(2)])
    assert first.status_code == 200
    assert first.json() == {"inserted": 2, "skipped": 0}

    again = send(test_client, [post(1), post(3)])
    assert again.json() == {"inserted": 1, "skipped": 1}

    item = session.scalar(select(RawItem).where(RawItem.title == "Pax8 billing is a mess 1"))
    assert item.metadata_["signal"] == "community_pain_candidate"
    assert item.metadata_["origin"] == "browser"
    assert item.metadata_["subreddit"] == "msp"
    assert item.metadata_["comments"] == 4


@pytest.mark.integration
def test_import_rejects_bad_payloads(client):
    test_client, _ = client
    assert send(test_client, [post(n) for n in range(101)]).status_code == 422
    assert send(test_client, [{"title": "no url", "content": ""}]).status_code == 422
    assert send(test_client, [post(content="x" * 20_001)]).status_code == 422
    response = test_client.post(
        "/api/import", json={"source": "msp-reviews", "items": [post()]}, headers=HEADERS
    )
    assert response.status_code == 422


@pytest.mark.integration
def test_import_needs_an_application_request(client):
    test_client, _ = client
    assert send(test_client, [post()], headers={}).status_code == 403


@pytest.mark.integration
def test_import_is_off_in_the_general_copy(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setenv("PROFILE", "general")
    assert send(test_client, [post()]).status_code == 404


def test_browser_source_is_never_queued_by_the_worker():
    assert "msp-browser-reddit" not in implemented_discovery_keys("msp")
