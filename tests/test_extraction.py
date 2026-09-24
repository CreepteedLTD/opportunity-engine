import asyncio
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.gateway import Gateway
from app.models import Observation, RawItem, Source, Task
from app.orchestration.extract import (
    EXTRACT,
    PROMPT_VERSION,
    ObservationDraft,
    extract_handler,
    is_grounded,
    load_prompt,
    messages_for,
    plan_extracting,
)
from app.orchestration.queue import claim, complete, start_run
from tests.test_llm import FakeProvider, reply

FOUND = """{"observations": [{"title": "Voice API price cut",
 "summary": "A realtime voice API now costs a tenth of last year.",
 "observation_type": "price_change", "topics": ["voice", "ai"],
 "why_interesting": "Changes what is affordable to build.",
 "novelty_score": 7, "commercial_signal_score": 6, "change_score": 9,
 "weirdness_score": 2, "confidence_score": 8,
 "evidence_quote": "now costs a tenth"}]}"""

INVENTED = FOUND.replace("now costs a tenth", "doubled its revenue in a week")
NOTHING = '{"observations": []}'


def an_item(session, *, title="Voice API price cut", content="The API now costs a tenth of 2025."):
    source = session.scalar(select(Source))
    if source is None:
        source = Source(
            name="Test source",
            source_type="news",
            base_url="https://example.com",
            collection_method="rss",
        )
        session.add(source)
        session.flush()
    item = RawItem(
        source_id=source.id,
        title=title,
        content=content,
        url=f"https://example.com/{uuid.uuid4()}",
        content_hash=uuid.uuid4().hex * 2,
    )
    session.add(item)
    session.flush()
    return item


def draft_quoting(quote):
    return ObservationDraft(
        title="T",
        summary="S",
        observation_type="other",
        topics=[],
        why_interesting="W",
        novelty_score=1,
        commercial_signal_score=1,
        change_score=1,
        weirdness_score=1,
        confidence_score=1,
        evidence_quote=quote,
    )


def a_run(session, key="daily:extract", budget="1.00"):
    run = start_run(session, workflow="daily", key=key, stage="extracting")
    run.budget_usd = Decimal(budget)
    session.commit()
    return run


def run_extraction(session, provider, run, budget_note=None):
    gateway = Gateway(provider)
    handler = extract_handler(gateway, model="fake/model")
    task = claim(session, owner="worker-a")
    output = asyncio.run(handler(session, task))
    complete(session, task, owner="worker-a", output=output)
    return output


@pytest.mark.integration
def test_stage_queues_each_unextracted_item_once(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        run.params = {}
        items = [an_item(session) for _ in range(3)]
        session.commit()

        plan_extracting(session, run)
        plan_extracting(session, run)
        session.commit()

        keys = sorted(session.scalars(select(Task.key)))
        assert keys == sorted(f"extract:{item.id}:{PROMPT_VERSION}" for item in items)


@pytest.mark.integration
def test_stage_respects_the_item_limit(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        run.params = {"extract_limit": 2}
        for _ in range(5):
            an_item(session)
        session.commit()

        plan_extracting(session, run)
        session.commit()

        assert len(list(session.scalars(select(Task)))) == 2


@pytest.mark.integration
def test_grounded_observation_is_saved_with_its_evidence(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        item = an_item(session)
        session.commit()
        plan_extracting(session, run)
        session.commit()

        output = run_extraction(session, FakeProvider(reply(FOUND)), run)

        assert output == {"observations": 1, "ungrounded": 0}
        saved = session.scalar(select(Observation))
        assert saved.title == "Voice API price cut"
        assert saved.observation_type == "price_change"
        assert saved.evidence_quote == "now costs a tenth"
        assert saved.prompt_version == PROMPT_VERSION
        assert saved.llm_call_id is not None
        assert session.get(RawItem, item.id).processing_status == "processed"


@pytest.mark.integration
def test_an_observation_whose_quote_is_not_in_the_source_is_dropped(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        an_item(session)
        session.commit()
        plan_extracting(session, run)
        session.commit()

        output = run_extraction(session, FakeProvider(reply(INVENTED)), run)

        assert output == {"observations": 0, "ungrounded": 1}
        assert session.scalar(select(Observation)) is None


@pytest.mark.integration
def test_finding_nothing_is_a_normal_result(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        item = an_item(session, title="Some app", content="Ranked #7 today.")
        session.commit()
        plan_extracting(session, run)
        session.commit()

        output = run_extraction(session, FakeProvider(reply(NOTHING)), run)

        assert output == {"observations": 0, "ungrounded": 0}
        assert session.get(RawItem, item.id).processing_status == "processed"


@pytest.mark.integration
def test_an_item_is_not_extracted_twice_for_the_same_prompt(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        an_item(session)
        session.commit()
        plan_extracting(session, run)
        session.commit()
        run_extraction(session, FakeProvider(reply(FOUND)), run)

        later = a_run(session, key="daily:later")
        plan_extracting(session, later)
        session.commit()

        assert session.scalar(select(Task).where(Task.run_id == later.id)) is None


@pytest.mark.integration
def test_running_out_of_budget_leaves_the_rest_for_the_next_run(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session, budget="0.00")
        for _ in range(3):
            an_item(session)
        session.commit()
        plan_extracting(session, run)
        session.commit()

        output = run_extraction(session, FakeProvider(reply(FOUND)), run)

        assert output == {"observations": 0, "skipped": "budget_exhausted"}
        remaining = sorted(session.scalars(select(Task.status)))
        assert remaining == ["cancelled", "cancelled", "succeeded"]
        assert session.scalar(select(Observation)) is None


@pytest.mark.integration
def test_only_the_extract_kind_is_planned(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        an_item(session)
        session.commit()

        plan_extracting(session, run)
        session.commit()

        assert session.scalar(select(Task.kind)) == EXTRACT


@pytest.mark.integration
def test_the_prompt_version_of_the_run_decides_the_task_keys(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        run = a_run(session)
        run.params = {"prompt_version": "observation_extractor_v2"}
        item = an_item(session)
        session.commit()

        plan_extracting(session, run)
        session.commit()

        assert session.scalar(select(Task.key)) == f"extract:{item.id}:observation_extractor_v2"


def test_each_prompt_version_is_its_own_file():
    assert "evidence_quote" in load_prompt("observation_extractor_v1")
    with pytest.raises(FileNotFoundError):
        load_prompt("no_such_prompt")


def test_messages_carry_the_chosen_prompt():
    item = SimpleNamespace(title="T", content="C", url="https://example.com")

    messages = messages_for(item, prompt_version="observation_extractor_v1")

    assert messages[0]["content"] == load_prompt("observation_extractor_v1")
    assert "https://example.com" in messages[1]["content"]


def test_typographic_punctuation_does_not_fail_grounding():
    item = SimpleNamespace(title="Agency tool", content="He solved his agency's problem.")

    assert is_grounded(item, draft_quoting("his agency’s problem"))
    assert is_grounded(item, draft_quoting("his agency's problem."))


def test_a_changed_number_still_fails_grounding():
    item = SimpleNamespace(title="Founder story", content="then hit $12.5k/mo after four tries.")

    assert not is_grounded(item, draft_quoting("then hit $12.5000/mo"))
