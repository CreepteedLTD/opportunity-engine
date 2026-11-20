import json

import pytest
from sqlalchemy.orm import Session

from app.evals.checks import export, score, seed
from app.models import OpportunityCheck
from tests.test_generate import an_opportunity


def item(id, crowded=None, doable=None):
    return {"id": id, "expect": {"crowded": crowded, "doable": doable}}


def result(id, outcome, crowded, doable):
    return {"id": id, "outcome": outcome, "crowded_verdict": crowded, "doable_verdict": doable}


def test_score_skips_unlabelled_checks():
    report = score(
        [item("a", crowded="pass"), item("b"), item("c", doable="fail")],
        [
            result("a", "screened_out", "fail", "pass"),
            result("b", "screened_out", "fail", "fail"),
            result("c", "screened_out", "pass", "fail"),
        ],
    )
    assert report["wrong_rejections"] == 1
    assert report["wrong_passes"] == 0
    assert report["crowded_agreement"] == "0/1"
    assert report["doable_agreement"] == "1/1"
    assert report["unlabelled"] == 1


def test_wrong_rejection_counted_once_per_item():
    report = score(
        [item("a", crowded="pass", doable="pass")],
        [result("a", "screened_out", "fail", "fail")],
    )
    assert report["wrong_rejections"] == 1


def test_missed_rejection_is_a_wrong_pass_and_unchecked_is_neither():
    report = score(
        [item("a", crowded="fail"), item("b", doable="fail")],
        [result("a", "passed", "pass", "pass"), result("b", "unchecked", "unsure", "unsure")],
    )
    assert report["wrong_passes"] == 1
    assert report["unchecked"] == 1


@pytest.mark.integration
def test_seed_writes_candidates_unlabelled(migrated_database, tmp_path):
    connection, _ = migrated_database
    path = tmp_path / "checks.json"
    with Session(connection) as session:
        an_opportunity(session, title="Open idea")
        gone = an_opportunity(session, title="Rejected idea")
        gone.status = "rejected"
        session.flush()
        seed(session, path)
    data = json.loads(path.read_text())
    [entry] = data["items"]
    assert entry["title"] == "Open idea"
    assert entry["expect"] == {"crowded": None, "doable": None}
    assert entry["target_user"] == "Dentists"


@pytest.mark.integration
def test_export_appends_overrides_once(migrated_database, tmp_path):
    connection, _ = migrated_database
    path = tmp_path / "checks.json"
    with Session(connection) as session:
        an_opportunity(session, title="Seeded")
        session.flush()
        seed(session, path)
        back = an_opportunity(session, title="Brought back")
        session.add(
            OpportunityCheck(
                opportunity_id=back.id,
                prompt_version="v",
                outcome="screened_out",
                crowded_verdict="fail",
                doable_verdict="pass",
                overridden_at=back.created_at,
            )
        )
        session.flush()
        export(session, path)
        export(session, path)
    items = json.loads(path.read_text())["items"]
    assert [i["title"] for i in items] == ["Seeded", "Brought back"]
    assert items[1]["expect"] == {"crowded": "pass", "doable": None}
