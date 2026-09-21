from calendar import timegm
from datetime import UTC, datetime
from urllib.parse import urljoin

import feedparser
import httpx
from pydantic import ValidationError

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url, plain_text


class RSSCollector:
    def __init__(self, client: httpx.AsyncClient, feed_url: str, *, recent_updates=False):
        self.client = client
        self.feed_url = feed_url
        self.recent_updates = recent_updates

    async def collect(self, context: CollectionContext) -> CollectionResult:
        feed = feedparser.parse(await fetch(self.client, self.feed_url))
        if not feed.version or (feed.bozo and not feed.entries):
            raise FetchError("Invalid RSS/Atom feed")
        result = CollectionResult(errors=int(bool(feed.bozo)))
        for entry in feed.entries:
            if len(result.items) >= context.max_results:
                break
            try:
                date = (
                    (entry.get("updated_parsed") if self.recent_updates else None)
                    or entry.get("published_parsed")
                    or entry.get("updated_parsed")
                )
                if date is None:
                    result.skipped += 1
                    continue
                published = datetime.fromtimestamp(timegm(date), UTC)
                if not context.includes(published):
                    result.skipped += 1
                    continue
                body = " ".join(part.value for part in entry.get("content", []))
                result.items.append(
                    CollectedItem(
                        external_id=entry.get("id"),
                        url=canonical_url(urljoin(self.feed_url, entry["link"])),
                        title=plain_text(entry["title"]),
                        content=plain_text(body or entry.get("summary", "")),
                        author=entry.get("author"),
                        published_at=published,
                        metadata={
                            "feed_url": self.feed_url,
                            **(
                                {
                                    "timestamp_kind": "feed_updated_or_published",
                                    "feed_published": entry.get("published"),
                                    "feed_updated": entry.get("updated"),
                                    "signal": "product_listing",
                                    "hunter": "New Business",
                                    "evidence_limit": (
                                        "Feed listing only; no verified revenue, "
                                        "popularity or launch date."
                                    ),
                                }
                                if self.recent_updates
                                else {}
                            ),
                        },
                    )
                )
            except (ValueError, KeyError, TypeError, OverflowError, ValidationError):
                result.errors += 1
        return result
