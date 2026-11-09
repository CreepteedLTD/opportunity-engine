from pathlib import Path
p=Path('outputs/opportunity-engine')
def w(n,s):
 f=p/n; f.parent.mkdir(parents=True,exist_ok=True); f.write_text(s.lstrip('\n'))
w('app/collectors/github.py','''
import json
import re
from datetime import datetime
from itertools import zip_longest

import httpx
from pydantic import ValidationError

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url

REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")


class GitHubReleasesCollector:
    """Bounded sampling of published releases from an explicit public watchlist."""

    def __init__(self, client: httpx.AsyncClient, repositories: tuple[str, ...]):
        if not 1 <= len(repositories) <= 10 or any(
            not REPOSITORY.fullmatch(repo) for repo in repositories
        ):
            raise ValueError("Provide 1–10 GitHub repositories in owner/name format")
        self.client = client
        self.repositories = tuple(dict.fromkeys(repo.lower() for repo in repositories))

    async def collect(self, context: CollectionContext) -> CollectionResult:
        result = CollectionResult()
        batches = []
        successful_requests = 0
        for repo in self.repositories:
            try:
                # One bounded page per repository; no asset or issue crawling.
                releases = json.loads(await fetch(
                    self.client, f"https://api.github.com/repos/{repo}/releases?per_page=100",
                    headers={"Accept": "application/vnd.github+json",
                             "X-GitHub-Api-Version": "2026-03-10"},
                ))
                if not isinstance(releases, list):
                    raise FetchError("Invalid GitHub release listing")
                successful_requests += 1
            except (FetchError, ValueError):
                result.errors += 1
                continue
            batch = []
            for release in releases[:100]:
                try:
                    if not isinstance(release, dict):
                        raise ValueError("Invalid release")
                    if release.get("draft") or not release.get("published_at"):
                        result.skipped += 1
                        continue
                    published = datetime.fromisoformat(release["published_at"])
                    if published.tzinfo is None:
                        raise ValueError("Release timestamp must include timezone")
                    if not context.includes(published):
                        result.skipped += 1
                        continue
                    release_id = release["id"]
                    if type(release_id) is not int or release_id < 1:
                        raise ValueError("Invalid release ID")
                    tag = release["tag_name"]
                    if not isinstance(tag, str) or not tag.strip():
                        raise ValueError("Missing release tag")
                    author = release.get("author") or {}
                    batch.append(CollectedItem(
                        external_id=f"{repo}:{release_id}",
                        url=canonical_url(release["html_url"]),
                        title=f"{repo} — {release.get('name') or tag}",
                        # Keep release Markdown verbatim as inert text; do not execute/render HTML.
                        content=release.get("body") or "",
                        author=author.get("login"), published_at=published,
                        metadata={"repository": repo, "tag": tag,
                                  "prerelease": bool(release.get("prerelease")),
                                  "content_format": "markdown"},
                    ))
                except (ValueError, KeyError, TypeError, AttributeError, ValidationError):
                    result.errors += 1
            batch.sort(key=lambda item: item.published_at, reverse=True)
            batches.append(batch)
        if not successful_requests:
            raise FetchError("All GitHub repositories failed")
        # Each repository gets a chance before one high-volume project fills the limit.
        for group in zip_longest(*batches):
            for item in group:
                if item is not None:
                    result.items.append(item)
                    if len(result.items) == context.max_results:
                        return result
        return result
''')
f=p/'app/collectors/http.py';s=f.read_text().replace('async def fetch(client: httpx.AsyncClient, url: str, max_bytes: int = 2_000_000) -> bytes:', '''async def fetch(
    client: httpx.AsyncClient, url: str, max_bytes: int = 2_000_000,
    *, headers: dict[str, str] | None = None,
) -> bytes:''').replace('client.stream("GET", url, follow_redirects=True)','client.stream("GET", url, follow_redirects=True, headers=headers)');f.write_text(s)
f=p/'app/sources/catalog.py';s=f.read_text().replace('    source_type: str','    source_type: str\n    repositories: tuple[str, ...] = ()'); s=s.rstrip()[:-1]+'''
    "openai": SourceDefinition(
        "OpenAI News", "https://openai.com/news/rss.xml", "rss", "official_blog"
    ),
    "deepmind": SourceDefinition(
        "Google DeepMind", "https://deepmind.google/blog/rss.xml", "rss", "official_blog"
    ),
    "google-ai": SourceDefinition(
        "Google AI", "https://blog.google/innovation-and-ai/technology/ai/rss/",
        "rss", "official_blog"
    ),
    "github-releases": SourceDefinition(
        "GitHub Releases", "https://github.com", "api", "developer",
        repositories=("ollama/ollama", "huggingface/transformers", "browser-use/browser-use"),
    ),
}
''';f.write_text(s)
w('app/collectors/registry.py','''
import httpx

from app.collectors.base import Collector
from app.collectors.github import GitHubReleasesCollector
from app.collectors.hacker_news import HackerNewsCollector
from app.collectors.rss import RSSCollector
from app.sources.catalog import CATALOG


def build_collector(key: str, client: httpx.AsyncClient) -> Collector:
    definition = CATALOG[key]
    if key == "hn":
        return HackerNewsCollector(client)
    if definition.repositories:
        return GitHubReleasesCollector(client, definition.repositories)
    if definition.method == "rss":
        return RSSCollector(client, definition.url)
    raise ValueError(f"No collector registered for {key}")
''')
f=p/'app/jobs/collect.py';s=f.read_text().replace('from app.collectors.hacker_news import HackerNewsCollector\nfrom app.collectors.rss import RSSCollector','from app.collectors.registry import build_collector');s=s.replace('    collector = (\n        HackerNewsCollector(client) if key == "hn" else RSSCollector(client, CATALOG[key].url)\n    )','    collector = build_collector(key, client)');f.write_text(s)
f=p/'tests/test_ingestion.py';s=f.read_text().replace('from app.services.ingestion import get_source, persist_result, seed_sources','from app.services.ingestion import get_source, persist_result, seed_sources\nfrom app.sources.catalog import CATALOG').replace('select_from(Source)) == 4','select_from(Source)) == len(CATALOG)');f.write_text(s)
