"""Reddit through its own free API (app-only OAuth), for the MSP copy."""

import json
from datetime import UTC, datetime

import httpx

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.http import FetchError, fetch

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API = "https://oauth.reddit.com"
# (subreddit, search terms or None for the newest posts)
FEEDS = (("msp", None), ("sysadmin", "MSP"))


class RedditCollector:
    def __init__(self, client, *, client_id, client_secret, user_agent, feeds=FEEDS):
        self.client = client
        self.client_id = client_id
        self.client_secret = client_secret
        self.user_agent = user_agent
        self.feeds = feeds

    async def token(self) -> str:
        try:
            response = await self.client.post(
                TOKEN_URL,
                auth=(self.client_id, self.client_secret),
                data={"grant_type": "client_credentials"},
                headers={"User-Agent": self.user_agent},
            )
            response.raise_for_status()
            return response.json()["access_token"]
        except (httpx.HTTPError, ValueError, KeyError):
            raise FetchError("Reddit token request failed") from None

    def listing_url(self, subreddit, terms, limit) -> str:
        if terms is None:
            return f"{API}/r/{subreddit}/new?limit={limit}&raw_json=1"
        return (
            f"{API}/r/{subreddit}/search?q={terms}&restrict_sr=1&sort=new&t=week"
            f"&limit={limit}&raw_json=1"
        )

    async def collect(self, context: CollectionContext) -> CollectionResult:
        result = CollectionResult()
        if not (self.client_id and self.client_secret):
            result.skipped = len(self.feeds)
            return result
        try:
            token = await self.token()
        except FetchError:
            result.errors += 1
            return result
        headers = {"Authorization": f"Bearer {token}", "User-Agent": self.user_agent}
        for subreddit, terms in self.feeds:
            try:
                body = json.loads(
                    await fetch(
                        self.client, self.listing_url(subreddit, terms, 100), headers=headers
                    )
                )
                children = body["data"]["children"]
            except (FetchError, ValueError, KeyError, TypeError):
                result.errors += 1
                continue
            for child in children:
                if len(result.items) >= context.max_results:
                    return result
                try:
                    item = self.item(child["data"], subreddit, context)
                except (KeyError, TypeError, ValueError):
                    result.errors += 1
                    continue
                if item is None:
                    result.skipped += 1
                else:
                    result.items.append(item)
        return result

    def item(self, post: dict, subreddit: str, context) -> CollectedItem | None:
        published = datetime.fromtimestamp(float(post["created_utc"]), tz=UTC)
        if post.get("stickied") or not context.includes(published):
            return None
        return CollectedItem(
            external_id=f"reddit:{post['id']}",
            url=f"https://www.reddit.com{post['permalink']}",
            title=post["title"],
            content=(post.get("selftext") or "")[:4000],
            author=post.get("author"),
            published_at=published,
            metadata={
                "hunter": "Money",
                "signal": "community_pain_candidate",
                "subreddit": subreddit,
                "score": post.get("score"),
                "comments": post.get("num_comments"),
                "coverage_scope": "r/msp newest posts and r/sysadmin posts mentioning MSP",
                "evidence_limit": "Post text only, no comments. Votes are not verified reach.",
            },
        )


def msp_reddit(client, settings) -> RedditCollector:
    secret = settings.reddit_client_secret
    return RedditCollector(
        client,
        client_id=settings.reddit_client_id,
        client_secret=secret.get_secret_value() if secret else None,
        user_agent=settings.reddit_user_agent,
    )
