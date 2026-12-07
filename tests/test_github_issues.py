import asyncio
from datetime import UTC, datetime, timedelta

import httpx

from app.collectors.base import CollectionContext
from app.collectors.github_issues import GitHubIssuesCollector
from app.collectors.registry import build_collector

NOW = datetime(2026, 12, 4, 12, tzinfo=UTC)


def issue(number, title, hours_ago=3, **extra):
    return {
        "number": number,
        "title": title,
        "body": "As an MSP we need this for every client tenant.",
        "html_url": f"https://github.com/amidaware/tacticalrmm/issues/{number}",
        "user": {"login": "msp-tech"},
        "created_at": (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z"),
        "comments": 4,
        "reactions": {"total_count": 9},
        "labels": [{"name": "enhancement"}],
        **extra,
    }


def collect(handler, repos=("amidaware/tacticalrmm",), limit=10):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await GitHubIssuesCollector(client, repos).collect(
                CollectionContext(since=NOW - timedelta(days=2), until=NOW, max_results=limit)
            )

    return asyncio.run(run())


def test_collects_new_issues_and_skips_pull_requests_and_old_ones():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json=[
                issue(10, "Alert templates: per-client escalation"),
                issue(11, "Bump deps", pull_request={"url": "x"}),
                issue(9, "Old request", hours_ago=24 * 5),
            ],
        )

    result = collect(handler)
    assert [i.title for i in result.items] == [
        "amidaware/tacticalrmm: Alert templates: per-client escalation"
    ]
    assert result.skipped == 2
    item = result.items[0]
    assert item.external_id == "amidaware/tacticalrmm#10"
    assert item.url == "https://github.com/amidaware/tacticalrmm/issues/10"
    assert "every client tenant" in item.content
    assert item.metadata["signal"] == "feature_request_candidate"
    assert item.metadata["reactions"] == 9 and item.metadata["labels"] == ["enhancement"]
    assert requests[0].url.params["sort"] == "created"
    assert requests[0].url.params["state"] == "all"


def test_one_failing_repository_keeps_the_others():
    def handler(request):
        if "/blocked/" in request.url.path:
            return httpx.Response(403)
        return httpx.Response(200, json=[issue(1, "Works")])

    result = collect(handler, repos=("blocked/repo", "amidaware/tacticalrmm"))
    assert len(result.items) == 1 and result.errors == 1


def test_registry_builds_github_issues_for_msp():
    assert isinstance(build_collector("msp-github", None), GitHubIssuesCollector)
