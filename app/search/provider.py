"""Web search behind one interface, so the provider is a configuration choice."""

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    published: str | None = None
    extra_snippets: tuple[str, ...] = ()


class SearchError(Exception):
    """The search could not be run. Never carries the key or the raw response."""


class BraveSearch:
    """Brave Search API: a real index, a free tier, and terms that allow this use."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        api_key: str,
        base_url: str = "https://api.search.brave.com/res/v1",
    ):
        self.client = client
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    async def search(self, query: str, *, count: int = 5, freshness: str | None = None):
        params = {"q": query, "count": min(count, 20), "extra_snippets": "true"}
        if freshness:
            params["freshness"] = freshness  # pd, pw, pm, py
        try:
            response = await self.client.get(
                f"{self.base_url}/web/search",
                params=params,
                headers={"X-Subscription-Token": self.api_key, "Accept": "application/json"},
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise SearchError(type(exc).__name__) from None
        return [
            SearchResult(
                title=entry.get("title", ""),
                url=entry["url"],
                snippet=entry.get("description", ""),
                published=entry.get("page_age"),
                extra_snippets=tuple(entry.get("extra_snippets") or ()),
            )
            for entry in (payload.get("web") or {}).get("results", [])
        ]
