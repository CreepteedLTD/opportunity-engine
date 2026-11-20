import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import OpportunityFeedback, OpportunityObservation
from tests.test_generate import an_observation, an_opportunity

SAME_ORIGIN = {"X-Requested-With": "OpportunityEngine"}


def client_for(session):
    app = create_app(Settings(_env_file=None))
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


@pytest.mark.integration
def test_list_detail_and_feedback(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        backed = an_opportunity(session, title="Backed idea")
        bare = an_opportunity(session, title="Bare idea")
        obs = an_observation(session)
        session.add(OpportunityObservation(opportunity_id=backed.id, observation_id=obs.id))
        session.commit()

        with client_for(session) as client:
            listed = client.get("/api/opportunities").json()
            assert [(o["title"], o["sources"]) for o in listed] == [
                ("Backed idea", 1),
                ("Bare idea", 0),
            ]

            detail = client.get(f"/api/opportunities/{backed.id}").json()
            assert detail["evidence"][0]["evidence_quote"] == "now costs a tenth"
            assert detail["feedback"] == []

            given = client.post(
                f"/api/opportunities/{bare.id}/feedback",
                json={"verdict": "not_interesting", "reason": "  crowded market "},
                headers=SAME_ORIGIN,
            ).json()
            assert given["status"] == "rejected"
            assert given["feedback"][0]["reason"] == "crowded market"

            assert [o["title"] for o in client.get("/api/opportunities").json()] == ["Backed idea"]
            rejected = client.get("/api/opportunities?view=rejected").json()
            assert [o["title"] for o in rejected] == ["Bare idea"]
            assert len(client.get("/api/opportunities?view=all").json()) == 2

            client.post(
                f"/api/opportunities/{bare.id}/feedback",
                json={"verdict": "park"},
                headers=SAME_ORIGIN,
            )
            history = client.get(f"/api/opportunities/{bare.id}").json()
            assert history["status"] == "parked"
            assert [f["verdict"] for f in history["feedback"]] == ["park", "not_interesting"]


@pytest.mark.integration
def test_feedback_needs_the_app_header_and_a_known_verdict(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        session.commit()
        with client_for(session) as client:
            path = f"/api/opportunities/{opp.id}/feedback"
            assert client.post(path, json={"verdict": "park"}).status_code == 403
            assert (
                client.post(path, json={"verdict": "love it"}, headers=SAME_ORIGIN).status_code
                == 422
            )
            missing = f"/api/opportunities/{uuid.uuid4()}/feedback"
            assert (
                client.post(missing, json={"verdict": "park"}, headers=SAME_ORIGIN).status_code
                == 404
            )
            assert client.get(f"/api/opportunities/{uuid.uuid4()}").status_code == 404
        assert session.scalar(select(OpportunityFeedback)) is None


def test_page_is_served():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert "Opportunities" in client.get("/opportunities").text
        assert client.get("/static/opportunities.js").status_code == 200


SAME_ORIGIN = {"X-Requested-With": "OpportunityEngine"}


def screened(session, title="Crowded idea", **values):
    from app.models import OpportunityCheck

    opp = an_opportunity(session, title=title)
    opp.status = "screened_out"
    check = OpportunityCheck(
        opportunity_id=opp.id,
        prompt_version="v",
        outcome="screened_out",
        crowded_verdict="fail",
        crowded_reason="14 similar products found. Hunter and Lusha already do this.",
        doable_verdict="pass",
        doable_reason="Software only.",
        competitors=[
            {"name": "Hunter", "url": "https://hunter.example/", "price": "$49", "quote": "q"}
        ],
        **values,
    )
    session.add(check)
    session.flush()
    return opp, check


@pytest.mark.integration
def test_screened_out_view_shows_reason(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        screened(session)
        an_opportunity(session, title="Open idea")
        session.commit()
        with client_for(session) as client:
            rejected = client.get("/api/opportunities?view=screened_out").json()
            new = client.get("/api/opportunities?view=new").json()
    [item] = rejected
    assert item["title"] == "Crowded idea"
    assert item["check"]["crowded_verdict"] == "fail"
    assert item["check"]["crowded_reason"].startswith("14 similar")
    assert item["check"]["competitors"][0]["name"] == "Hunter"
    assert [i["title"] for i in new] == ["Open idea"]
    assert new[0]["check"] is None


@pytest.mark.integration
def test_bring_back_moves_to_new_and_records_override(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp, check = screened(session)
        session.commit()
        with client_for(session) as client:
            assert client.post(f"/api/opportunities/{opp.id}/bring-back").status_code == 403
            back = client.post(f"/api/opportunities/{opp.id}/bring-back", headers=SAME_ORIGIN)
        assert back.status_code == 200
        assert back.json()["status"] == "candidate"
        assert back.json()["check"]["overridden"] is True
        session.refresh(check)
        assert check.overridden_at is not None


@pytest.mark.integration
def test_bring_back_only_from_screened_out(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        session.commit()
        with client_for(session) as client:
            response = client.post(f"/api/opportunities/{opp.id}/bring-back", headers=SAME_ORIGIN)
    assert response.status_code == 409


@pytest.mark.integration
def test_brought_back_idea_stays_back(migrated_database):
    import asyncio

    from app.llm.gateway import Gateway
    from app.models import Task
    from app.orchestration.check import check_handler
    from app.orchestration.queue import enqueue
    from tests.test_extraction import a_run
    from tests.test_llm import FakeProvider

    connection, _ = migrated_database
    with Session(connection) as session:
        opp, _ = screened(session)
        session.commit()
        with client_for(session) as client:
            client.post(f"/api/opportunities/{opp.id}/bring-back", headers=SAME_ORIGIN)
        run = a_run(session, key="daily:late-check")
        enqueue(
            session, run, kind="check_opportunity", key="late", input={"opportunity": str(opp.id)}
        )
        task = session.scalar(select(Task).where(Task.key == "late"))
        output = asyncio.run(check_handler(Gateway(FakeProvider()), model="m")(session, task))
        assert output == {"skipped": "already_checked"}
        session.refresh(opp)
        assert opp.status == "candidate"
