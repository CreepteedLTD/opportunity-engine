from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.main import create_app
from app.models import (
    LlmCall,
    OpportunityCheck,
    OpportunityFeedback,
    OpportunityObservation,
    ResearchQuestion,
)
from tests.test_extraction import a_run
from tests.test_generate import an_observation, an_opportunity

LONG_AGO = datetime.now(UTC) - timedelta(days=30)


def backed_by(session, opp, *observations, at=None):
    for obs in observations:
        session.add(
            OpportunityObservation(
                opportunity_id=opp.id,
                observation_id=obs.id,
                created_at=at or datetime.now(UTC),
            )
        )


@pytest.mark.integration
def test_the_week_is_ranked_and_explained(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        liked = an_opportunity(session, title="Liked idea")
        liked.status = "promising"
        session.add(
            ResearchQuestion(
                opportunity_id=liked.id,
                question_type="pricing",
                question="What do rivals charge?",
                status="inconclusive",
                confidence="low",
                prompt_version="v",
            )
        )
        well_backed = an_opportunity(session, title="Well backed idea")
        backed_by(session, well_backed, an_observation(session), an_observation(session))
        an_opportunity(session, title="Bare idea")
        rejected = an_opportunity(session, title="Rejected idea")
        rejected.status = "rejected"
        session.add(
            OpportunityFeedback(
                opportunity_id=rejected.id, verdict="not_interesting", reason="crowded"
            )
        )
        old = an_opportunity(session, title="Old idea")
        old.created_at = LONG_AGO
        backed_by(session, old, an_observation(session, title="Old evidence"), at=LONG_AGO)
        backed_by(session, old, an_observation(session, title="Fresh evidence"))
        an_observation(session, title="Unused signal")
        kept = an_opportunity(session, title="Kept anyway")
        kept.status = "parked"
        session.add(
            OpportunityCheck(
                opportunity_id=kept.id,
                prompt_version="v",
                outcome="screened_out",
                crowded_verdict="fail",
                crowded_reason="20 similar products found.",
                doable_verdict="pass",
            )
        )
        crowded = an_opportunity(session, title="Crowded idea")
        crowded.status = "screened_out"
        session.add(
            OpportunityCheck(
                opportunity_id=crowded.id,
                prompt_version="v",
                outcome="screened_out",
                crowded_verdict="fail",
                crowded_reason="14 similar products found.",
                doable_verdict="pass",
            )
        )
        session.add(
            OpportunityCheck(
                opportunity_id=well_backed.id,
                prompt_version="v",
                outcome="passed",
                crowded_verdict="pass",
                crowded_reason="3 similar products found.",
                doable_verdict="pass",
                doable_reason="Software only.",
            )
        )
        run = a_run(session, key="daily:shortlist")
        session.add(
            LlmCall(
                run_id=run.id,
                step_key="s",
                purpose="extract",
                provider="fake",
                model="fake",
                prompt_version="v",
                cost_usd=Decimal("0.0125"),
                status="succeeded",
            )
        )
        session.commit()

        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        with TestClient(app) as client:
            week = client.get("/api/shortlist").json()
            past = client.get("/api/shortlist?weeks_back=2").json()

    titles = [p["title"] for p in week["strongest"]]
    assert titles[:2] == ["Liked idea", "Well backed idea"]
    assert "Rejected idea" not in titles
    assert set(titles) == {"Liked idea", "Well backed idea", "Bare idea", "Old idea"}
    first = week["strongest"][0]
    assert first["biggest_unknown"] == "What do rivals charge?"
    assert week["strongest"][1]["biggest_unknown"] == "Not researched yet."
    assert week["strongest"][1]["observations"] == 2
    assert week["strongest"][1]["check"]["crowded_reason"] == "3 similar products found."
    assert week["strongest"][0]["check"] is None
    assert "Crowded idea" not in titles
    assert [(s["title"], s["reason"]) for s in week["screened_out"]] == [
        ("Crowded idea", "14 similar products found.")
    ]
    assert past["screened_out"] == []
    assert week["strengthened"] == [
        {"id": str(old.id), "title": "Old idea", "status": "candidate", "new_observations": 1}
    ]
    assert [o["title"] for o in week["unused_observations"]] == ["Unused signal"]
    assert [(d["title"], d["reason"]) for d in week["decided"]] == [("Rejected idea", "crowded")]
    [source] = week["sources"]
    assert source["observations"] == 5 and source["used"] == 4
    assert week["spent_usd"] == "0.0125"
    assert past["strongest"] == [] and past["spent_usd"] == "0.0000"


def test_page_is_served():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        assert "Weekly shortlist" in client.get("/shortlist").text
        assert client.get("/static/shortlist.js").status_code == 200
