import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.msp import msp_collector
from app.config import Settings
from app.models import Task
from app.orchestration.daily import DAILY
from app.orchestration.queue import start_run
from app.orchestration.service import run_params
from app.search.provider import SearchResult
from app.services.ingestion import seed_sources
from app.sources.catalog import implemented_discovery_keys

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)
SEARCH_KEYS = {
    "msp-communities",
    "msp-reviews",
    "msp-freelance",
    "msp-microsoft",
    "msp-hudu",
    "msp-news",
}
MSP_KEYS = SEARCH_KEYS | {"msp-reddit", "msp-github"}


def context():
    return CollectionContext(since=NOW - timedelta(days=2), until=NOW)


def found(url, title="Datto RMM Reviews", snippet="What do you dislike? The patching is slow"):
    return SearchResult(title=title, url=url, snippet=snippet, published="2026-11-30T10:00:00")


def searching(*pages):
    asked = []

    async def search(query, freshness):
        asked.append((query, freshness))
        return pages[len(asked) - 1] if len(asked) <= len(pages) else []

    return search, asked


def test_general_profile_is_unchanged():
    assert implemented_discovery_keys() == implemented_discovery_keys("general")
    assert not any(k.startswith("msp-") for k in implemented_discovery_keys("general"))
    params = run_params(Settings(profile="general"))
    assert params["profile"] == "general"
    assert not {"prompt_version", "generator_prompt_version", "checker_prompt_version"} & set(
        params
    )


def test_msp_profile_collects_only_msp_sources():
    assert set(implemented_discovery_keys("msp")) == MSP_KEYS


def test_msp_run_params_pick_msp_prompts():
    params = run_params(Settings(profile="msp"))
    assert params["profile"] == "msp"
    assert params["prompt_version"] == "observation_extractor_msp_v1"
    assert params["generator_prompt_version"] == "opportunity_generator_msp_v2"
    assert params["checker_prompt_version"] == "opportunity_checker_msp_v1"


def test_msp_collector_drops_foreign_hosts():
    search, _ = searching(
        [
            found("https://www.g2.com/products/datto-rmm/reviews"),
            found("https://example.com/datto-rmm-review"),
        ]
    )
    result = asyncio.run(msp_collector("msp-reviews", search).collect(context()))
    assert [i.url for i in result.items] == ["https://www.g2.com/products/datto-rmm/reviews"]
    assert result.skipped == 1
    assert result.items[0].metadata["signal"] == "product_feedback_candidate"


def test_msp_freelance_keeps_only_job_posts():
    search, asked = searching(
        [
            found(
                "https://www.upwork.com/freelance-jobs/apply/Integrate-Teams-with-Autotask_~02/",
                title="Integrate Microsoft Teams Chat with Autotask",
            ),
            found("https://www.upwork.com/freelance-jobs/data-entry/", title="Data Entry Jobs"),
        ]
    )
    result = asyncio.run(msp_collector("msp-freelance", search).collect(context()))
    assert [i.title for i in result.items] == [
        "Integrate Microsoft Teams Chat with Autotask"
    ]
    assert result.skipped == 1
    assert asked[0][1] == "py"


def test_msp_sources_survive_empty_search():
    for key in SEARCH_KEYS:
        search, asked = searching()
        result = asyncio.run(msp_collector(key, search).collect(context()))
        assert result.items == [] and result.errors == 0
        assert asked


def test_plan_collecting_follows_run_profile(migrated_database):
    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = start_run(session, workflow="daily", key="daily:msp", stage="collecting")
        run.params = {"country": "US", "limit": 10, "profile": "msp"}

        DAILY[0].plan(session, run)
        session.commit()

        queued = session.scalars(select(Task.input).where(Task.run_id == run.id))
        assert {entry["source"] for entry in queued} == MSP_KEYS


def test_collect_command_queues_msp_sources_in_msp_copy(migrated_database):
    from app.jobs.collect import queue_collection

    connection, _ = migrated_database
    with Session(connection) as session:
        seed_sources(session)
        run = queue_collection(session, Settings(profile="msp"), country="us", limit=5)
        assert run.params["checker_prompt_version"] == "opportunity_checker_msp_v1"
        queued = session.scalars(select(Task.input).where(Task.run_id == run.id))
        assert {entry["source"] for entry in queued} == MSP_KEYS


def test_check_backfill_uses_msp_checker_in_msp_copy(migrated_database):
    from app.orchestration.check import start_backfill

    connection, _ = migrated_database
    with Session(connection) as session:
        run = start_backfill(session, Settings(profile="msp"))
        assert run.params["profile"] == "msp"
        assert run.params["checker_prompt_version"] == "opportunity_checker_msp_v1"


def kept_urls(key, *urls):
    search, _ = searching([found(url) for url in urls])
    return [i.url for i in asyncio.run(msp_collector(key, search).collect(context())).items]


def test_msp_microsoft_keeps_forum_threads_only():
    assert kept_urls(
        "msp-microsoft",
        "https://techcommunity.microsoft.com/discussions/partner/email-signatures/123",
        "https://techcommunity.microsoft.com/blog/azure/lighthouse-guide/456",
        "https://learn.microsoft.com/en-us/answers/questions/5881127/creating-a-gdap",
        "https://learn.microsoft.com/en-us/partner-center/gdap-introduction",
    ) == [
        "https://techcommunity.microsoft.com/discussions/partner/email-signatures/123",
        "https://learn.microsoft.com/en-us/answers/questions/5881127/creating-a-gdap",
    ]


def test_msp_hudu_keeps_discussion_posts_only():
    assert kept_urls(
        "msp-hudu",
        "https://community.hudu.com/discussions/post/itglue-hudu-migration-abc",
        "https://community.hudu.com/discussions",
        "https://www.hudu.com/pricing",
    ) == ["https://community.hudu.com/discussions/post/itglue-hudu-migration-abc"]


def test_msp_news_keeps_channele2e_news_only():
    assert kept_urls(
        "msp-news",
        "https://www.channele2e.com/news/msps-face-uneven-return",
        "https://www.channele2e.com/events",
        "https://www.msspalert.com/news/x",
    ) == ["https://www.channele2e.com/news/msps-face-uneven-return"]


def test_upwork_searches_are_quoted_job_posts():
    from app.collectors.msp import FREELANCE_QUERIES

    assert all(q.startswith("site:upwork.com/freelance-jobs/apply ") for q in FREELANCE_QUERIES)
    assert all('"' in q for q in FREELANCE_QUERIES)
