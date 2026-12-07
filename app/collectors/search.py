"""Targeted web search as a collector: a fixed, readable list of queries, no crawling."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from urllib.parse import urlsplit

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.normalize import canonical_url, plain_text
from app.llm.gateway import BudgetExceeded
from app.search.provider import SearchError, SearchResult

Search = Callable[[str, str], Awaitable[list[SearchResult]]]

# Brave returns nothing for subreddit paths or exact phrases over a short window,
# so these are plain keyword searches over the past month; repeats dedupe on storage.
REDDIT_QUERIES = [
    "site:reddit.com small business is there a tool",
    "site:reddit.com SaaS I would pay for",
    "site:reddit.com freelancer tedious manual process",
    "site:reddit.com small business software too expensive alternative",
    "site:reddit.com how do you manage clients spreadsheet",
]
CHANGE_QUERIES = [
    "new regulation small businesses must comply 2026",
    "platform API pricing change developers",
    "marketplace fee change sellers",
    "AI model price cut per token",
    "now available in new countries payments launch",
]
PRODUCT_HUNT_QUERIES = [
    "site:producthunt.com reviews too expensive",
    "site:producthunt.com reviews missing feature alternative",
    "site:producthunt.com reviews switched from",
    "site:producthunt.com I built this because",
    "site:producthunt.com launch would you pay",
]


def published(value: str | None, fallback: datetime) -> datetime:
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        parsed = None
    if parsed is None:
        return fallback
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class SearchCollector:
    def __init__(
        self,
        search: Search | None,
        queries,
        *,
        hunter,
        signal,
        coverage,
        host=None,
        freshness="pw",
        hosts=(),
        path=None,
    ):
        self.search = search
        self.freshness = freshness
        self.queries = queries
        self.hunter = hunter
        self.signal = signal
        self.coverage = coverage
        self.hosts = (host, *hosts) if host else tuple(hosts)
        self.path = path

    def wanted(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if self.hosts and not any(host == h or host.endswith("." + h) for h in self.hosts):
            return False
        prefixes = (self.path,) if isinstance(self.path, str) else self.path
        return not prefixes or parts.path.startswith(tuple(prefixes))

    async def collect(self, context: CollectionContext) -> CollectionResult:
        result = CollectionResult()
        if self.search is None:
            result.skipped = len(self.queries)
            return result
        seen = set()
        for query in context.queries or self.queries:
            try:
                page = await self.search(query, self.freshness)
            except (SearchError, BudgetExceeded):
                result.errors += 1
                continue
            for found in page:
                if len(result.items) >= context.max_results:
                    return result
                try:
                    url = canonical_url(found.url)
                except ValueError:
                    result.errors += 1
                    continue
                if url in seen or not self.wanted(url):
                    result.skipped += 1
                    continue
                seen.add(url)
                snippets = dict.fromkeys(
                    plain_text(text) for text in (found.snippet, *found.extra_snippets)
                )
                result.items.append(
                    CollectedItem(
                        url=url,
                        title=plain_text(found.title) or url,
                        content="\n".join(s for s in snippets if s),
                        published_at=published(found.published, context.until),
                        metadata={
                            "hunter": self.hunter,
                            "signal": self.signal,
                            "query": query,
                            "coverage_scope": self.coverage,
                            "evidence_limit": (
                                "Search-result excerpts, not the full page. "
                                "Reach and engagement are not verified."
                            ),
                        },
                    )
                )
        return result


def reddit(search: Search | None) -> SearchCollector:
    return SearchCollector(
        search,
        REDDIT_QUERIES,
        hunter="Weirdness",
        signal="community_pain_candidate",
        coverage="Small-business, SaaS and freelancer Reddit threads, last month, via Brave Search",
        host="reddit.com",
        freshness="pm",
    )


def market_changes(search: Search | None) -> SearchCollector:
    return SearchCollector(
        search,
        CHANGE_QUERIES,
        hunter="Change",
        signal="market_change_candidate",
        coverage="Pricing, platform and regulatory change queries, last week, via Brave Search",
    )


def product_hunt(search: Search | None) -> SearchCollector:
    return SearchCollector(
        search,
        PRODUCT_HUNT_QUERIES,
        hunter="New Business",
        signal="product_feedback_candidate",
        coverage="Product Hunt reviews and launch comments, last month, via Brave Search",
        host="producthunt.com",
        freshness="pm",
    )
