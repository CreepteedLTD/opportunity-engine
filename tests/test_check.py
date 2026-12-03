import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm.gateway import Gateway
from app.models import OpportunityCheck, Task
from app.orchestration.check import (
    CHECK,
    CROWDED_AT,
    Judgement,
    check_handler,
    plan_checking,
    verdicts,
)
from app.orchestration.extract import load_prompt
from app.search.gateway import SearchGateway
from app.search.provider import SearchError, SearchResult
from tests.test_extraction import a_run
from tests.test_generate import an_opportunity
from tests.test_llm import FakeProvider, reply
from tests.test_research import work
from tests.test_search import FakeSearch

NAMES = [f"Tool{n}" for n in range(CROWDED_AT)]
RESULTS = {
    "R1": {"title": "Acme invoices", "url": "https://acme.example/", "text": "Acme from $9/month"},
    "R2": {"title": "Bolt", "url": "https://bolt.example/", "text": "Bolt costs $19 a month"},
    "R3": {"title": "Cora", "url": "https://cora.example/", "text": "Cora plans start at $29"},
    "R4": {
        "title": "Best invoice tools",
        "url": "https://list.example/",
        "text": "Our picks: " + ", ".join(NAMES),
    },
    "R5": {"title": "Zapier", "url": "https://zapier.example/", "text": "Zapier automates it"},
}


def judgement(**values):
    base = {
        "competitors": [],
        "list_articles": [],
        "giant_gives_free": None,
        "crowded_reason": "Reason.",
        "doable": "pass",
        "blockers": [],
        "doable_reason": "Software only.",
    }
    return Judgement(**(base | values))


def competitor(ref, name, quote, price=None):
    return {"ref": ref, "name": name, "price": price, "quote": quote}


def test_three_paid_competitors_pass():
    out = verdicts(
        judgement(
            competitors=[
                competitor("R1", "Acme", "Acme from $9/month", "$9/month"),
                competitor("R2", "Bolt", "Bolt costs $19 a month", "$19"),
                competitor("R3", "Cora", "Cora plans start at $29", "$29"),
            ]
        ),
        RESULTS,
    )
    assert out["crowded_verdict"] == "pass" and out["outcome"] == "passed"
    assert [c["name"] for c in out["competitors"]] == ["Acme", "Bolt", "Cora"]
    assert out["competitors"][0]["url"] == "https://acme.example/"


def test_twelve_products_from_a_list_article_fail():
    quote = "Our picks: " + ", ".join(NAMES)
    out = verdicts(
        judgement(list_articles=[{"ref": "R4", "products": NAMES, "quote": quote}]),
        RESULTS,
    )
    assert out["crowded_verdict"] == "fail" and out["outcome"] == "screened_out"
    assert out["crowded_reason"].startswith(f"{CROWDED_AT} similar products found.")


def test_uncited_products_do_not_count():
    named = [competitor("R4", n, n) for n in NAMES[:10]]
    named += [competitor("R1", "Ghost", "Ghost is great"), competitor("R9", "Nope", "x")]
    out = verdicts(judgement(competitors=named), RESULTS)
    assert out["crowded_verdict"] == "pass"
    assert "Ghost" not in [c["name"] for c in out["competitors"]]
    assert len(out["competitors"]) == 10


def test_products_not_in_the_result_are_not_counted():
    article = {"ref": "R4", "products": NAMES[:11] + ["Invented"], "quote": "Our picks"}
    out = verdicts(judgement(list_articles=[article]), RESULTS)
    assert out["list_articles"][0]["products"] == NAMES[:11]
    assert out["crowded_verdict"] == "pass"


def test_list_articles_add_distinct_names_only():
    article = {"ref": "R4", "products": NAMES[:11], "quote": "Our picks"}
    out = verdicts(
        judgement(
            competitors=[competitor("R4", "tool0", "Tool0")],
            list_articles=[article],
        ),
        RESULTS,
    )
    assert out["crowded_verdict"] == "pass"


def test_free_giant_fails():
    giant = {"ref": "R5", "who": "Zapier", "quote": "Zapier automates it"}
    out = verdicts(judgement(giant_gives_free=giant), RESULTS)
    assert out["crowded_verdict"] == "fail" and out["outcome"] == "screened_out"
    assert "Zapier" in out["crowded_reason"]


def test_uncited_giant_is_ignored():
    giant = {"ref": "R5", "who": "Google", "quote": "Google does it free"}
    assert verdicts(judgement(giant_gives_free=giant), RESULTS)["crowded_verdict"] == "pass"


def test_licence_blocker_fails():
    blockers = [{"kind": "licence", "detail": "UAE legal consultancy licence"}]
    out = verdicts(judgement(doable="fail", blockers=blockers), RESULTS)
    assert out["doable_verdict"] == "fail" and out["outcome"] == "screened_out"
    assert out["blockers"] == blockers


def test_not_doable_without_a_named_blocker_is_unsure():
    out = verdicts(judgement(doable="fail"), RESULTS)
    assert out["doable_verdict"] == "unsure" and out["outcome"] == "unchecked"


def test_unsure_doable_is_unchecked():
    assert verdicts(judgement(doable="unsure"), RESULTS)["outcome"] == "unchecked"


QUERIES = json.dumps({"queries": ["invoice app freelancers", "invoice tool alternatives"]})
FOUND = [
    SearchResult(title=f"Tool{n}", url=f"https://t{n}.example/", snippet=f"Tool{n} sends invoices")
    for n in range(CROWDED_AT)
]


def crowded_reply():
    competitors = [
        competitor(f"R{n + 1}", f"Tool{n}", f"Tool{n} sends invoices") for n in range(CROWDED_AT)
    ]
    return reply(json.dumps(judgement(competitors=competitors).model_dump()))


@pytest.mark.integration
def test_candidate_is_checked_once(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(QUERIES), crowded_reply())
    search = FakeSearch(FOUND[:6], FOUND[6:])
    with Session(connection) as session:
        opp = an_opportunity(session)
        checked = an_opportunity(session, title="Already checked")
        session.add(
            OpportunityCheck(
                opportunity_id=checked.id,
                prompt_version="v",
                outcome="passed",
                crowded_verdict="pass",
                doable_verdict="pass",
            )
        )
        run = a_run(session, key="daily:check")
        plan_checking(session, run)
        plan_checking(session, run)
        session.commit()
        tasks = session.scalars(select(Task).where(Task.kind == CHECK)).all()
        assert [t.input["opportunity"] for t in tasks] == [str(opp.id)]

        handler = check_handler(Gateway(provider), model="m", search_gateway=SearchGateway(search))
        output = work(session, handler, CHECK)

        assert output["outcome"] == "screened_out"
        assert [q[1] for q in search.queries] == [10, 10]
        row = session.scalar(
            select(OpportunityCheck).where(OpportunityCheck.opportunity_id == opp.id)
        )
        assert row.outcome == "screened_out" and len(row.competitors) == CROWDED_AT
        assert row.llm_call_id is not None
        session.refresh(opp)
        assert opp.status == "screened_out"


def test_vendor_will_build_blocker_fails():
    blockers = [{"kind": "vendor_will_build", "detail": "NinjaOne shipped patch reports"}]
    out = verdicts(judgement(doable="fail", blockers=blockers), RESULTS)
    assert out["doable_verdict"] == "fail" and out["outcome"] == "screened_out"
    assert out["blockers"] == blockers


@pytest.mark.integration
def test_check_records_profile_prompt_version(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(QUERIES), crowded_reply())
    search = FakeSearch(FOUND[:6], FOUND[6:])
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="daily:check-msp")
        run.params = {"checker_prompt_version": "opportunity_checker_msp_v1"}
        plan_checking(session, run)
        session.commit()
        handler = check_handler(Gateway(provider), model="m", search_gateway=SearchGateway(search))
        work(session, handler, CHECK)

        judge_prompt = provider.calls[1][0]["content"]
        assert judge_prompt == load_prompt("opportunity_checker_msp_v1")
        row = session.scalar(
            select(OpportunityCheck).where(OpportunityCheck.opportunity_id == opp.id)
        )
        assert row.prompt_version == "opportunity_checker_msp_v1"


class FailingSearch:
    async def search(self, query, *, count=5, freshness=None):
        raise SearchError("down")


@pytest.mark.integration
def test_search_failure_leaves_idea_shown_unchecked(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(QUERIES))
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="daily:check-fail")
        plan_checking(session, run)
        session.commit()
        handler = check_handler(
            Gateway(provider), model="m", search_gateway=SearchGateway(FailingSearch())
        )
        assert work(session, handler, CHECK)["outcome"] == "unchecked"
        row = session.scalar(select(OpportunityCheck))
        assert row.crowded_verdict == "unsure" and row.doable_verdict == "unsure"
        session.refresh(opp)
        assert opp.status == "candidate"
        assert len(provider.calls) == 1


@pytest.mark.integration
def test_no_search_configured_is_unchecked(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="daily:check-nosearch")
        plan_checking(session, run)
        session.commit()
        handler = check_handler(Gateway(FakeProvider()), model="m")
        assert work(session, handler, CHECK)["outcome"] == "unchecked"
        session.refresh(opp)
        assert opp.status == "candidate"


@pytest.mark.integration
def test_overridden_idea_is_not_screened_out(migrated_database):
    connection, _ = migrated_database
    provider = FakeProvider(reply(QUERIES), crowded_reply())
    with Session(connection) as session:
        opp = an_opportunity(session)
        run = a_run(session, key="daily:check-late")
        plan_checking(session, run)
        session.add(
            OpportunityCheck(
                opportunity_id=opp.id,
                prompt_version="v",
                outcome="screened_out",
                crowded_verdict="fail",
                doable_verdict="pass",
                overridden_at=run.created_at,
            )
        )
        session.commit()
        handler = check_handler(
            Gateway(provider), model="m", search_gateway=SearchGateway(FakeSearch(FOUND))
        )
        assert work(session, handler, CHECK) == {"skipped": "already_checked"}
        session.refresh(opp)
        assert opp.status == "candidate"
