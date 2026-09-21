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
                releases = json.loads(
                    await fetch(
                        self.client,
                        f"https://api.github.com/repos/{repo}/releases?per_page=30",
                        headers={
                            "Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2026-03-10",
                        },
                    )
                )
                if not isinstance(releases, list):
                    raise FetchError("Invalid GitHub release listing")
                successful_requests += 1
            except (FetchError, ValueError):
                result.errors += 1
                continue
            batch = []
            for release in releases[:30]:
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
                    batch.append(
                        CollectedItem(
                            external_id=f"{repo}:{release_id}",
                            url=canonical_url(release["html_url"]),
                            title=f"{repo} — {release.get('name') or tag}",
                            # Keep Markdown as inert text; never render release HTML.
                            content=release.get("body") or "",
                            author=author.get("login"),
                            published_at=published,
                            metadata={
                                "repository": repo,
                                "tag": tag,
                                "prerelease": bool(release.get("prerelease")),
                                "content_format": "markdown",
                            },
                        )
                    )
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
