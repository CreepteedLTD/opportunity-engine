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
