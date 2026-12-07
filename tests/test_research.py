import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import get_session
from app.llm.gateway import Gateway
from app.main import create_app
from app.models import ResearchQuestion, Run, Task
from app.orchestration.queue import claim, complete
from app.orchestration.research import (
    ANSWER,
    PLAN,
    answer_handler,
    plan_handler,
    plan_researching,
)
from app.search.gateway import SearchGateway
from app.search.provider import SearchResult
from tests.test_extraction import a_run
from tests.test_generate import an_opportunity
from tests.test_llm import FakeProvider, reply
from tests.test_search import FakeSearch

SAME_ORIGIN = {"X-Requested-With": "OpportunityEngine"}

PLANNED = json.dumps(
    {
        "questions": [
            {
                "question_type": "competitors",
                "question": "Who sells voice receptionists to dentists?",
                "queries": ["dental AI receptionist", "dentist answering service AI"],
            },
            {
                "question_type": "pricing",
                "question": "What do they charge?",
                "queries": ["dental AI receptionist pricing"],
            },
        ]
    }
)

RESULTS = [
    SearchResult(
        title="Arini AI receptionist for dental offices",
        url="https://arini.example/",
        snippet="Arini answers every call for <strong>dental</strong> practices.",
        extra_snippets=("Plans start at $299 per month per location.",),
    ),
    SearchResult(title="Other", url="https://other.example/", snippet="Unrelated"),
]


def answered(citations, answered=True, confidence="medium"):
    return json.dumps(
        {
            "finding": "Arini sells this for $299 a month per location.",
            "citations": citations,
            "confidence": confidence,
            "answered": answered,
        }
    )


def work(session, handler, kind):
    task = session.scalar(select(Task).where(Task.kind == kind, Task.status == "pending"))
    claimed = claim(session, owner="worker-a")
    assert claimed.id == task.id
    output = asyncio.run(handler(session, claimed))
    complete(session, claimed, owner="worker-a", output=output)
    return output


@pytest.mark.integration
def test_only_interesting_unresearched_opportunities_are_planned(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        wanted = an_opportunity(session, title="Wanted")
        wanted.status = "promising"
        done = an_opportunity(session, title="Done")
        done.status = "promising"
        an_opportunity(session, title="New candidate")
        session.add(
            ResearchQuestion(
                opportunity_id=done.id,
                question_type="other",
                question="Q",
                prompt_version="v",
            )
        )
        run = a_run(session, key="daily:research")
        run.params = {"research_limit": 5}

        plan_researching(session, run)
        session.commit()

        tasks = session.scalars(select(Task).where(Task.kind == PLAN)).all()
        assert [t.input["opportunity"] for t in tasks] == [str(wanted.id)]


@pytest.mark.integration
def test_questions_are_planned_searched_and_answered_with_grounded_quotes(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(
        reply(PLANNED),
        reply(
            answered(
                [
                    {"ref": "R1", "quote": "Plans start at $299 per month"},
                    {"ref": "R2", "quote": "$299 per month"},
                    {"ref": "R9", "quote": "anything"},
                ]
            )
        ),
        reply(answered([{"ref": "R1", "quote": "free forever"}])),
    )
    search = FakeSearch(RESULTS, RESULTS[:1], RESULTS)
    gateway = Gateway(provider)
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="research:one")
        run.params = {"research_opportunities": [str(opp.id)]}
        plan_researching(session, run)
        session.commit()

        assert work(session, plan_handler(gateway, model="m"), PLAN) == {"questions": 2}
        answer = answer_handler(gateway, model="m", search_gateway=SearchGateway(search))
        first = work(session, answer, ANSWER)
        second = work(session, answer, ANSWER)

        assert first == {"results": 2, "cited": 1, "ungrounded": 2}
        assert second == {"results": 2, "cited": 0, "ungrounded": 1}
        assert [q[0] for q in search.queries] == [
            "dental AI receptionist",
            "dentist answering service AI",
            "dental AI receptionist pricing",
        ]
        prompt = provider.calls[1][1]["content"]
        assert "R1 Arini AI receptionist for dental offices (https://arini.example/)" in prompt
        assert "Plans start at $299 per month per location." in prompt

        by_type = {q.question_type: q for q in session.scalars(select(ResearchQuestion)).all()}
        competitors, pricing = by_type["competitors"], by_type["pricing"]
        assert competitors.status == "answered" and competitors.confidence == "medium"
        assert competitors.sources == [
            {
                "url": "https://arini.example/",
                "title": "Arini AI receptionist for dental offices",
                "quote": "Plans start at $299 per month",
            }
        ]
        assert pricing.status == "inconclusive" and pricing.confidence == "low"
        assert pricing.completed_at is not None


@pytest.mark.integration
def test_without_search_a_question_fails_plainly(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="research:nosearch")
        run.params = {"research_opportunities": [str(opp.id)]}
        plan_researching(session, run)
        session.commit()
        gateway = Gateway(FakeProvider(reply(PLANNED)))
        work(session, plan_handler(gateway, model="m"), PLAN)

        assert work(session, answer_handler(gateway, model="m"), ANSWER) == {"skipped": "no_search"}
        failed = session.scalar(select(ResearchQuestion).where(ResearchQuestion.status == "failed"))
        assert "not configured" in failed.finding


@pytest.mark.integration
def test_interesting_starts_research_once_and_detail_shows_it(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        session.commit()
        app = create_app(Settings(_env_file=None))
        app.dependency_overrides[get_session] = lambda: session
        with TestClient(app) as client:
            path = f"/api/opportunities/{opp.id}"
            given = client.post(
                f"{path}/feedback", json={"verdict": "interesting"}, headers=SAME_ORIGIN
            ).json()
            assert given["researching"] is True
            assert given["research"] == []
            runs = session.scalars(select(Run).where(Run.workflow == "research")).all()
            assert len(runs) == 1
            assert runs[0].params == {"research_opportunities": [str(opp.id)]}

            session.add(
                ResearchQuestion(
                    opportunity_id=opp.id,
                    run_id=runs[0].id,
                    question_type="pricing",
                    question="What do they charge?",
                    status="answered",
                    finding="$299 a month.",
                    confidence="medium",
                    sources=[{"url": "https://a.example/", "title": "A", "quote": "$299"}],
                    prompt_version="v",
                )
            )
            session.commit()
            client.post(f"{path}/feedback", json={"verdict": "interesting"}, headers=SAME_ORIGIN)
            assert session.query(Run).filter(Run.workflow == "research").count() == 1

            shown = client.get(path).json()
            assert shown["research"][0]["finding"] == "$299 a month."
            assert shown["research"][0]["sources"][0]["quote"] == "$299"

            assert client.post(f"{path}/research").status_code == 403
            again = client.post(f"{path}/research", headers=SAME_ORIGIN)
            assert again.status_code == 200
            assert session.query(Run).filter(Run.workflow == "research").count() == 2
