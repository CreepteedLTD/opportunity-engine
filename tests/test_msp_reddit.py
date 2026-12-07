import asyncio
from datetime import UTC, datetime, timedelta

import httpx

from app.collectors.base import CollectionContext
from app.collectors.reddit_api import RedditCollector
from app.collectors.registry import build_collector

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)


def post(id, title, hours_ago=1, **extra):
    return {
        "kind": "t3",
        "data": {
            "id": id,
            "title": title,
            "selftext": "We still reconcile Pax8 invoices against the PSA by hand.",
            "permalink": f"/r/msp/comments/{id}/slug/",
            "author": "someone",
            "created_utc": (NOW - timedelta(hours=hours_ago)).timestamp(),
            "score": 12,
            "num_comments": 7,
            "stickied": False,
            **extra,
        },
    }


def listing(*posts):
    return {"kind": "Listing", "data": {"children": list(posts)}}


def collect(handler, *, client_id="id", client_secret="secret", limit=10):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await RedditCollector(
                client, client_id=client_id, client_secret=client_secret, user_agent="test/0.1"
            ).collect(
                CollectionContext(since=NOW - timedelta(days=2), until=NOW, max_results=limit)
            )

    return asyncio.run(run())


def reddit_api(requests, pages):
    def handler(request):
        requests.append(request)
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json={"access_token": "tok", "token_type": "bearer"})
        return httpx.Response(200, json=pages[request.url.path])

    return handler


def test_collects_recent_posts_with_oauth():
    requests = []
    result = collect(
        reddit_api(
            requests,
            {
                "/r/msp/new": listing(
                    post("a1", "Pax8 billing reconciliation is killing us"),
                    post("a2", "Weekly vendor thread", stickied=True),
                    post("a3", "Old post", hours_ago=24 * 5),
                ),
                "/r/sysadmin/search": listing(post("b1", "Our MSP can't onboard us properly")),
            },
        )
    )
    assert [i.title for i in result.items] == [
        "Pax8 billing reconciliation is killing us",
        "Our MSP can't onboard us properly",
    ]
    assert result.skipped == 2
    first = result.items[0]
    assert first.url == "https://www.reddit.com/r/msp/comments/a1/slug/"
    assert first.external_id == "reddit:a1"
    assert "Pax8 invoices" in first.content
    assert first.metadata["signal"] == "community_pain_candidate"
    assert first.metadata["subreddit"] == "msp"
    assert first.metadata["comments"] == 7

    token, *listings = requests
    assert token.method == "POST" and token.headers["User-Agent"] == "test/0.1"
    assert all(r.url.host == "oauth.reddit.com" for r in listings)
    assert all(r.headers["Authorization"] == "Bearer tok" for r in listings)
    assert listings[1].url.params["q"] == "MSP"
    assert listings[1].url.params["restrict_sr"] == "1"


def test_without_credentials_it_skips_and_calls_nothing():
    requests = []
    result = collect(reddit_api(requests, {}), client_id=None, client_secret=None)
    assert result.items == [] and result.errors == 0 and result.skipped == 2
    assert requests == []


def test_failed_token_is_an_error_not_a_crash():
    result = collect(lambda r: httpx.Response(401))
    assert result.items == [] and result.errors == 1


def test_one_failing_subreddit_keeps_the_other():
    def handler(request):
        if request.url.path == "/api/v1/access_token":
            return httpx.Response(200, json={"access_token": "tok"})
        if request.url.path == "/r/msp/new":
            return httpx.Response(503)
        return httpx.Response(200, json=listing(post("b1", "MSP question")))

    result = collect(handler)
    assert [i.title for i in result.items] == ["MSP question"]
    assert result.errors == 1


def test_respects_limit():
    requests = []
    posts = [post(f"p{n}", f"Post {n}") for n in range(5)]
    result = collect(
        reddit_api(requests, {"/r/msp/new": listing(*posts), "/r/sysadmin/search": listing()}),
        limit=3,
    )
    assert len(result.items) == 3


def test_registry_builds_reddit_collector_for_msp():
    assert isinstance(build_collector("msp-reddit", None), RedditCollector)
