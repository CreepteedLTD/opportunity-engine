import asyncio
import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.gateway import Gateway
from app.models import Observation, Opportunity, OpportunityObservation, Task
from app.orchestration.generate import GENERATE, generate_handler, plan_generating
from app.orchestration.queue import claim, complete
from tests.test_extraction import a_run, an_item
from tests.test_llm import FakeProvider, reply


def an_observation(session, title="Voice API price cut", considered=False):
    item = an_item(session)
    obs = Observation(
        raw_item_id=item.id,
        source_id=item.source_id,
        title=title,
        summary="A realtime voice API now costs a tenth of last year.",
        observation_type="price_change",
        why_interesting="Cheaper to build.",
        novelty_score=7,
        commercial_signal_score=6,
        change_score=9,
        weirdness_score=2,
        confidence_score=8,
        evidence_quote="now costs a tenth",
        source_url=item.url,
        observed_at=datetime.now(UTC),
        considered_at=datetime.now(UTC) if considered else None,
    )
    session.add(obs)
    session.flush()
    return obs


def an_opportunity(session, title="Voice receptionist for dentists"):
    opp = Opportunity(
        title=title,
        summary="S",
        opportunity_type="ai_service",
        target_user="Dentists",
        problem_or_behavior="Missed calls",
        proposed_mechanism="Voice agent answers",
        why_now="Voice got cheap",
        distribution_hypothesis="Cold email",
        monetization_hypothesis="$99/month",
        time_to_test="One week",
        prompt_version="opportunity_generator_v1",
    )
    session.add(opp)
    session.flush()
    return opp


def proposal(refs, title="Voice receptionist for salons"):
    return {
        "title": title,
        "summary": "Answer missed calls for hair salons.",
        "opportunity_type": "ai_service",
        "target_user": "Salon owners",
        "problem_or_behavior": "Missed booking calls",
        "proposed_mechanism": "A voice agent books appointments",
        "why_now": "Voice API costs a tenth of last year",
        "distribution_hypothesis": "Instagram DMs to salons",
        "monetization_hypothesis": "$49/month",
        "time_to_test": "Landing page and 20 salon calls, one week",
        "observation_refs": refs,
    }


def generated(opportunities=(), supporting=()):
    return json.dumps({"opportunities": list(opportunities), "supporting": list(supporting)})


def run_generation(session, provider):
    handler = generate_handler(Gateway(provider), model="fake/model")
    task = claim(session, owner="worker-a")
    output = asyncio.run(handler(session, task))
    complete(session, task, owner="worker-a", output=output)
    return output


def planned(session, run):
    plan_generating(session, run)
    session.commit()
    return session.scalar(select(Task).where(Task.kind == GENERATE))


@pytest.mark.integration
def test_nothing_is_planned_without_new_observations(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        an_observation(session, considered=True)
        session.commit()
        assert planned(session, run) is None


@pytest.mark.integration
def test_the_batch_is_fixed_when_planned(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        new = an_observation(session)
        old = an_observation(session, considered=True)
        opp = an_opportunity(session)
        session.commit()
        task = planned(session, run)
        assert task.input == {
            "new": [str(new.id)],
            "earlier": [str(old.id)],
            "existing": [str(opp.id)],
        }


@pytest.mark.integration
def test_a_proposal_is_saved_with_its_observations(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        new = an_observation(session)
        old = an_observation(session, title="Salons lose bookings", considered=True)
        session.commit()
        planned(session, run)

        provider = FakeProvider(reply(generated([proposal(["N1", "E1"])])))
        output = run_generation(session, provider)

        assert output == {"opportunities": 1, "linked": 0, "unsupported": 0}
        opp = session.scalar(select(Opportunity))
        assert opp.title == "Voice receptionist for salons"
        assert opp.status == "candidate"
        assert opp.llm_call_id is not None
        links = set(session.scalars(select(OpportunityObservation.observation_id)))
        assert links == {new.id, old.id}
        prompt = provider.calls[0][1]["content"]
        assert "N1 [price_change] Voice API price cut" in prompt
        assert "E1 [price_change] Salons lose bookings" in prompt


@pytest.mark.integration
def test_a_proposal_resting_only_on_earlier_or_unknown_observations_is_dropped(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        an_observation(session)
        an_observation(session, considered=True)
        session.commit()
        planned(session, run)

        output = run_generation(
            session, FakeProvider(reply(generated([proposal(["E1"]), proposal(["N9"])])))
        )

        assert output == {"opportunities": 0, "linked": 0, "unsupported": 2}
        assert session.scalar(select(Opportunity)) is None


@pytest.mark.integration
def test_new_evidence_for_an_existing_opportunity_is_linked_not_duplicated(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        new = an_observation(session)
        opp = an_opportunity(session)
        session.commit()
        planned(session, run)

        supporting = [{"opportunity_ref": "P1", "observation_refs": ["N1"]}]
        output = run_generation(session, FakeProvider(reply(generated(supporting=supporting))))

        assert output == {"opportunities": 0, "linked": 1, "unsupported": 0}
        assert session.scalar(select(Opportunity.id)) == opp.id
        link = session.scalar(select(OpportunityObservation))
        assert (link.opportunity_id, link.observation_id) == (opp.id, new.id)


@pytest.mark.integration
def test_finding_nothing_still_marks_the_batch_considered(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        obs = an_observation(session)
        session.commit()
        planned(session, run)

        output = run_generation(session, FakeProvider(reply(generated())))

        assert output == {"opportunities": 0, "linked": 0, "unsupported": 0}
        session.refresh(obs)
        assert obs.considered_at is not None
        plan_generating(session, a_run(session, key="daily:next"))
        session.commit()
        assert len(session.scalars(select(Task).where(Task.kind == GENERATE)).all()) == 1


@pytest.mark.integration
def test_running_out_of_budget_leaves_the_batch_for_the_next_run(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session, budget="0.00")
        obs = an_observation(session)
        session.commit()
        planned(session, run)

        output = run_generation(session, FakeProvider(reply(generated())))

        assert output == {"opportunities": 0, "skipped": "budget_exhausted"}
        session.refresh(obs)
        assert obs.considered_at is None


@pytest.mark.integration
def test_a_zero_limit_switches_generation_off(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        run.params = {"generate_limit": 0}
        an_observation(session)
        session.commit()
        assert planned(session, run) is None


def test_blank_or_unknown_refs_are_invalid_so_the_model_is_asked_again():
    import pytest
    from pydantic import ValidationError

    from app.orchestration.generate import Generation

    draft = {
        "title": "t",
        "summary": "s",
        "opportunity_type": "saas",
        "target_user": "u",
        "problem_or_behavior": "p",
        "proposed_mechanism": "m",
        "why_now": "w",
        "distribution_hypothesis": "d",
        "monetization_hypothesis": "m",
        "time_to_test": "t",
    }
    for refs in ([""], ["first one"], ["P1"]):
        with pytest.raises(ValidationError):
            Generation.model_validate({"opportunities": [{**draft, "observation_refs": refs}]})
    with pytest.raises(ValidationError):
        Generation.model_validate(
            {"supporting": [{"opportunity_ref": "", "observation_refs": ["N1"]}]}
        )
    ok = Generation.model_validate(
        {
            "opportunities": [{**draft, "observation_refs": ["N1", "E12"]}],
            "supporting": [{"opportunity_ref": "P3", "observation_refs": ["N2"]}],
        }
    )
    assert ok.opportunities[0].observation_refs == ["N1", "E12"]
