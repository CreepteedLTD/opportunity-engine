import json
from datetime import UTC, datetime

import httpx
from pydantic import ValidationError

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url, plain_text

API = "https://hacker-news.firebaseio.com/v0"


class HackerNewsCollector:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def collect(self, context: CollectionContext) -> CollectionResult:
        modes = context.queries or ["top", "new", "show"]
        if not set(modes) <= {"top", "new", "show", "ask"}:
            raise ValueError("HN queries must be top, new, show, or ask")
        result = CollectionResult()
        lists = []
        for mode in dict.fromkeys(modes):
            ids = json.loads(await fetch(self.client, f"{API}/{mode}stories.json"))
            if not isinstance(ids, list) or any(type(i) is not int or i < 1 for i in ids):
                raise FetchError("Invalid HN listing")
            lists.append(ids)
        # Round-robin prevents top stories from consuming the entire request budget.
        seen = set()
        candidates = []
        for index in range(max(map(len, lists), default=0)):
            for ids in lists:
                if index < len(ids) and ids[index] not in seen:
                    seen.add(ids[index])
                    candidates.append(ids[index])
        for item_id in candidates[: context.max_results * 3]:
            if len(result.items) >= context.max_results:
                break
            try:
                item = json.loads(await fetch(self.client, f"{API}/item/{item_id}.json"))
                if (
                    not item
                    or item.get("dead")
                    or item.get("deleted")
                    or item.get("type") != "story"
                ):
                    result.skipped += 1
                    continue
                published = datetime.fromtimestamp(item["time"], UTC)
                if not context.includes(published):
                    result.skipped += 1
                    continue
                discussion = f"https://news.ycombinator.com/item?id={item_id}"
                result.items.append(
                    CollectedItem(
                        external_id=str(item_id),
                        url=canonical_url(item.get("url") or discussion),
                        title=plain_text(item["title"]),
                        content=plain_text(item.get("text", "")),
                        author=item.get("by"),
                        published_at=published,
                        metadata={
                            "score": item.get("score", 0),
                            "comments": item.get("descendants", 0),
                            "discussion_url": discussion,
                        },
                    )
                )
            except (
                FetchError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OverflowError,
                OSError,
                ValidationError,
            ):
                result.errors += 1
        return result
