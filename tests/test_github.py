import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from app.collectors.base import CollectionContext
from app.collectors.github import GitHubReleasesCollector
from app.collectors.http import FetchError
from app.collectors.registry import build_collector
from app.collectors.rss import RSSCollector

FIXTURE = Path(__file__).parent / "fixtures/releases.json"


def collect(handler, repositories=("example/tool",), limit=20):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await GitHubReleasesCollector(client, repositories).collect(
                CollectionContext(
                    since=datetime(2026, 9, 17, tzinfo=UTC),
                    until=datetime(2026, 9, 18, tzinfo=UTC),
                    max_results=limit,
                )
            )

    return asyncio.run(run())


def test_normalization_dates_drafts_and_partial_errors():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=FIXTURE.read_bytes())

    result = collect(handler)
    assert len(result.items) == 2
    assert result.skipped == 3 and result.errors == 2
    assert result.items[0].metadata["prerelease"] is True
    assert result.items[0].title == "example/tool — v2.1-rc1"
    assert result.items[1].author == "maintainer"
    assert "<code>markup</code>" in result.items[1].content
    assert result.items[1].external_id == "example/tool:101"
    assert len(requests) == 1
    assert requests[0].url.params["per_page"] == "30"
    assert requests[0].headers["X-GitHub-Api-Version"] == "2026-03-10"


def test_repository_failure_does_not_discard_good_data():
    result = collect(
        lambda r: (
            httpx.Response(403)
            if "/blocked/" in r.url.path
            else httpx.Response(200, json=[json.loads(FIXTURE.read_text())[0]])
        ),
        ("blocked/tool", "example/tool"),
    )
    assert len(result.items) == 1 and result.errors == 1


@pytest.mark.parametrize("payload,status", [({"message": "error"}, 200), ([], 403), ("bad", 200)])
def test_all_repositories_failed(payload, status):
    with pytest.raises(FetchError, match="All GitHub"):
        collect(lambda r: httpx.Response(status, json=payload))


def test_fair_limit_and_repository_namespacing():
    release = json.loads(FIXTURE.read_text())[0]
    result = collect(
        lambda r: httpx.Response(200, json=[release, dict(release, id=999)]),
        ("one/tool", "two/tool"),
        limit=2,
    )
    assert [i.external_id for i in result.items] == ["one/tool:101", "two/tool:101"]


def test_empty_release_list_is_success():
    result = collect(lambda r: httpx.Response(200, json=[]))
    assert not result.items and result.errors == 0


@pytest.mark.parametrize(
    "repos", [(), ("../tool",), ("https://example.com/x",), ("owner/tool?token=x",), ("a/b",) * 11]
)
def test_reject_invalid_watchlist(repos):
    with pytest.raises(ValueError):
        GitHubReleasesCollector(None, repos)


def test_registry_routes_official_feeds():
    for key in ("openai", "google-ai", "deepmind"):
        assert isinstance(build_collector(key, None), RSSCollector)
    assert isinstance(build_collector("github-releases", None), GitHubReleasesCollector)
