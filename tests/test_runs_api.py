import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import Run, Source, Task
from app.orchestration.queue import enqueue, start_run
from app.services.ingestion import seed_sources
from app.sources.catalog import CATALOG

HEADERS = {"X-Requested-With": "OpportunityEngine"}


@pytest.fixture
def client(migrated_database):
    connection, _ = migrated_database
    app = create_app(Settings(_env_file=None))
    session = Session(connection)
    app.dependency_overrides[get_session] = lambda: session
    with TestClient(app) as test_client:
        yield test_client, session
    session.close()


def only_app_store(session):
    seed_sources(session)
    for source in session.scalars(select(Source)):
        source.enabled = source.name == CATALOG["app-store"].name
    session.commit()


@pytest.mark.integration
def test_manual_run_is_queued_for_the_worker(client):
    test_client, session = client
    only_app_store(session)

    response = test_client.post("/api/runs", json={"country": "US", "limit": 5}, headers=HEADERS)

    assert response.status_code == 201
    body = response.json()
    assert body["key"].startswith("manual:")
    assert body["stage"] == "collecting"
    task = session.scalar(select(Task))
    assert task.input == {"source": "app-store", "country": "US", "limit": 5}
    assert float(session.scalar(select(Run.budget_usd))) > 0
    assert task.status == "pending"


@pytest.mark.integration
def test_manual_run_in_msp_copy_uses_msp_sources_and_prompts(client, monkeypatch):
    test_client, session = client
    seed_sources(session)
    monkeypatch.setenv("PROFILE", "msp")

    response = test_client.post("/api/runs", json={"country": "US", "limit": 5}, headers=HEADERS)

    assert response.status_code == 201
    run = session.get(Run, uuid.UUID(response.json()["id"]))
    assert run.params["profile"] == "msp"
    assert run.params["checker_prompt_version"] == "opportunity_checker_msp_v1"
    sources = {
        t.input["source"] for t in session.scalars(select(Task).where(Task.run_id == run.id))
    }
    assert sources == {
        "msp-communities",
        "msp-reviews",
        "msp-freelance",
        "msp-reddit",
        "msp-microsoft",
        "msp-hudu",
        "msp-news",
        "msp-github",
    }


@pytest.mark.integration
def test_manual_run_needs_an_application_request(client):
    test_client, session = client
    only_app_store(session)

    assert test_client.post("/api/runs", json={}).status_code == 403
    assert session.scalar(select(Run)) is None


@pytest.mark.integration
def test_run_list_counts_tasks_by_state(client):
    test_client, session = client
    run = start_run(session, workflow="daily", key="daily:list", stage="collecting")
    enqueue(session, run, kind="collect_source", key="a", input={})
    enqueue(session, run, kind="collect_source", key="b", input={})
    session.scalar(select(Task).where(Task.key == "b")).status = "dead"
    session.commit()

    body = test_client.get("/api/runs").json()

    assert body[0]["key"] == "daily:list"
    assert body[0]["tasks"] == {"pending": 1, "dead": 1}


@pytest.mark.integration
def test_run_detail_shows_each_task(client):
    test_client, session = client
    run = start_run(session, workflow="daily", key="daily:detail", stage="collecting")
    enqueue(session, run, kind="collect_source", key="collect:one", input={"source": "app-store"})
    session.commit()

    body = test_client.get(f"/api/runs/{run.id}").json()

    assert body["key"] == "daily:detail"
    assert body["tasks"][0]["key"] == "collect:one"
    assert body["tasks"][0]["attempts"] == 0
    assert test_client.get(f"/api/runs/{uuid.uuid4()}").status_code == 404


@pytest.mark.integration
def test_dead_task_can_be_sent_back_to_the_queue(client):
    test_client, session = client
    run = start_run(session, workflow="daily", key="daily:retry", stage="collecting")
    enqueue(session, run, kind="collect_source", key="collect:dead", input={})
    task = session.scalar(select(Task))
    task.status, task.attempts, task.last_error = "dead", 3, "boom"
    session.commit()

    response = test_client.post(f"/api/tasks/{task.id}/retry", headers=HEADERS)

    assert response.status_code == 200
    session.refresh(task)
    assert task.status == "pending"
    assert task.attempts == 0
    assert test_client.post(f"/api/tasks/{task.id}/retry", headers=HEADERS).status_code == 409
