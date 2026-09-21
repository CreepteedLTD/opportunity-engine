"""Bounded featured founder-story listings; never follows article links."""

import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from app.collectors.base import CollectedItem, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url

PAGE = "https://www.indiehackers.com/"
MONEY = re.compile(r"\b(mrr|arr|revenue|profit\w*|income|monetiz\w*)\b|[$€£]", re.I)


class FeaturedStories(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.found = False
        self.link = None
        self.field = None
        self.hidden = 0
        self.stories = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "div":
            if self.depth:
                self.depth += 1
            elif not self.found and "featured" in classes:
                self.found = True
                self.depth = 1
        if not self.depth:
            return
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag == "a" and "story__text-link" in classes:
            self.link = {"url": attrs.get("href", ""), "title": [], "summary": []}
        if self.link is not None:
            if "story__title" in classes:
                self.field = "title"
            elif "story__summary" in classes:
                self.field = "summary"

    def handle_data(self, data):
        if self.depth and self.link is not None and self.field and not self.hidden:
            self.link[self.field].append(data)

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        if tag in {"h3", "p"}:
            self.field = None
        if tag == "a" and self.link is not None:
            self.stories.append(
                {k: " ".join(v).strip() if isinstance(v, list) else v for k, v in self.link.items()}
            )
            self.link = None
            self.field = None
        if tag == "div":
            self.depth -= 1


class FounderStoriesCollector:
    def __init__(self, client):
        self.client = client

    async def collect(self, context):
        parser = FeaturedStories()
        parser.feed((await fetch(self.client, PAGE)).decode("utf-8"))
        if not parser.found or not parser.stories:
            raise FetchError("Featured founder listing layout unavailable")
        result = CollectionResult()
        seen = set()
        now = datetime.now(UTC)
        for story in parser.stories[:50]:
            if len(result.items) >= min(context.max_results, 50):
                break
            try:
                url = canonical_url(urljoin(PAGE, story["url"]))
                parts = urlsplit(url)
                if parts.hostname != "www.indiehackers.com" or not parts.path.startswith("/post/"):
                    raise ValueError("Unexpected story link")
                if not story["title"] or not story["summary"]:
                    raise ValueError("Missing listing evidence")
                if url in seen or not MONEY.search(story["title"] + " " + story["summary"]):
                    result.skipped += 1
                    continue
                seen.add(url)
                result.items.append(
                    CollectedItem(
                        url=url,
                        title=story["title"],
                        content=story["title"] + "\n" + story["summary"],
                        published_at=now,
                        metadata={
                            "surface": "featured-founder-stories",
                            "listing_url": PAGE,
                            "hunters": ["Money", "New Business"],
                            "timestamp_kind": "collection_time",
                            "source_published_at": None,
                            "revenue_verified": False,
                            "evidence_limit": (
                                "Public listing excerpt only. Revenue is a reported claim, "
                                "not verified. Publication date unknown; "
                                "date shown is collection time."
                            ),
                        },
                    )
                )
            except (ValueError, TypeError):
                result.errors += 1
        if result.errors and not result.items:
            raise FetchError("Featured founder entries could not be parsed")
        return result
