import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.evals.run import run_dataset
from app.evals.score import ItemResult, score
from app.llm.gateway import Gateway
from app.orchestration.extract import ObservationDraft
from app.orchestration.queue import start_run
from tests.test_extraction import FOUND, NOTHING
from tests.test_llm import FakeProvider, reply

DATASET = {
    "version": "test",
    "items": [
        {
            "id": "story",
            "source": "Indie Hackers",
            "title": "Voice API price cut",
            "content": "The API now costs a tenth of 2025.",
            "url": "https://example.com/story",
            "expect": "observation",
            "note": "States a price cut.",
        },
        {
            "id": "keyword",
            "source": "Google Trends",
            "title": "xbox",
            "content": "xbox - US trending search.",
            "url": "https://example.com/keyword",
            "expect": "nothing",
            "note": "A bare keyword.",
        },
    ],
}


def draft(**changes):
    values = dict(
        title="T",
        summary="S",
        observation_type="price_change",
        topics=[],
        why_interesting="W",
        novelty_score=5,
        commercial_signal_score=5,
        change_score=5,
        weirdness_score=5,
        confidence_score=5,
        evidence_quote="now costs a tenth",
    )
    values.update(changes)
    return ObservationDraft(**values)


def result(id, expect, **changes):
    values = dict(
        id=id,
        expect=expect,
        observations=[],
        grounded=0,
        ungrounded=0,
        restated=0,
        cost_usd=Decimal("0"),
        latency_ms=100,
    )
    values.update(changes)
    return ItemResult(**values)


def test_invented_observations_and_misses_are_counted():
    report = score(
        [
            result("a", "nothing", grounded=1, observations=[draft()]),
            result("b", "nothing"),
            result("c", "observation", grounded=1, observations=[draft()]),
            result("d", "observation"),
        ]
    )

    assert report["invented"] == 1
    assert report["invented_rate"] == 0.5
    assert report["found"] == 1
    assert report["recall"] == 0.5


def test_items_that_could_go_either_way_are_not_scored():
    report = score(
        [
            result("a", "either", grounded=1, observations=[draft()]),
            result("b", "nothing"),
        ]
    )

    assert report["scored"] == 1
    assert report["items"] == 2
    assert report["invented"] == 0


def test_ungrounded_and_restated_quotes_are_reported():
    report = score(
        [
            result(
                "a",
                "observation",
                grounded=1,
                ungrounded=2,
                restated=1,
                observations=[draft()],
            )
        ]
    )

    assert report["ungrounded"] == 2
    assert report["ungrounded_rate"] == pytest.approx(2 / 3)
    assert report["restated"] == 1


def test_cost_and_latency_are_totalled():
    report = score(
        [
            result("a", "nothing", cost_usd=Decimal("0.002"), latency_ms=100),
            result("b", "nothing", cost_usd=Decimal("0.004"), latency_ms=300),
        ]
    )

    assert report["cost_usd"] == pytest.approx(0.006)
    assert report["avg_latency_ms"] == 200


@pytest.mark.integration
def test_running_the_dataset_scores_each_item(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(FOUND, cost=0.002), reply(NOTHING, cost=0.002))
    with Session(connection) as session:
        run = start_run(session, workflow="eval", key="eval:test")
        run.budget_usd = Decimal("1.00")
        session.commit()

        report = asyncio.run(
            run_dataset(session, run, DATASET, Gateway(provider), model="fake/model")
        )

        assert report["found"] == 1
        assert report["invented"] == 0
        assert report["recall"] == 1.0
        assert [item["id"] for item in report["details"]] == ["story", "keyword"]
        # Cost and latency come from the recorded calls, not from the provider object.
        assert report["avg_latency_ms"] == 12
        assert report["cost_usd"] == pytest.approx(0.004)


@pytest.mark.integration
def test_a_repeated_eval_run_costs_nothing(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(FOUND), reply(NOTHING))
    with Session(connection) as session:
        run = start_run(session, workflow="eval", key="eval:twice")
        run.budget_usd = Decimal("1.00")
        session.commit()
        gateway = Gateway(provider)

        first = asyncio.run(run_dataset(session, run, DATASET, gateway, model="fake/model"))
        second = asyncio.run(run_dataset(session, run, DATASET, gateway, model="fake/model"))

        assert provider.replies == []
        assert first["found"] == second["found"]


def test_the_saved_dataset_is_usable():
    dataset = json.loads(Path("evals/dataset.json").read_text())

    assert dataset["version"]
    assert len(dataset["items"]) >= 50
    expectations = {item["expect"] for item in dataset["items"]}
    assert expectations <= {"observation", "nothing", "either"}
    assert all(item["id"] and item["note"] for item in dataset["items"])
    assert len({item["id"] for item in dataset["items"]}) == len(dataset["items"])
