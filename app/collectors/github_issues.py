"""New issues in open-source MSP tools: feature requests written by the people who run them."""

import json
from datetime import datetime

from pydantic import ValidationError

from app.collectors.base import CollectedItem, CollectionContext, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url


class GitHubIssuesCollector:
    def __init__(self, client, repositories: tuple[str, ...]):
        self.client = client
        self.repositories = repositories

    async def collect(self, context: CollectionContext) -> CollectionResult:
        result = CollectionResult()
        for repo in self.repositories:
            try:
                issues = json.loads(
                    await fetch(
                        self.client,
                        f"https://api.github.com/repos/{repo}/issues"
                        "?state=all&sort=created&direction=desc&per_page=30",
                        headers={"Accept": "application/vnd.github+json"},
                    )
                )
                if not isinstance(issues, list):
                    raise FetchError("Invalid GitHub issue listing")
            except (FetchError, ValueError):
                result.errors += 1
                continue
            for issue in issues:
                if len(result.items) >= context.max_results:
                    return result
                try:
                    created = datetime.fromisoformat(issue["created_at"])
                    if "pull_request" in issue or not context.includes(created):
                        result.skipped += 1
                        continue
                    result.items.append(
                        CollectedItem(
                            external_id=f"{repo}#{issue['number']}",
                            url=canonical_url(issue["html_url"]),
                            title=f"{repo}: {issue['title']}",
                            content=(issue.get("body") or "")[:8000],
                            author=(issue.get("user") or {}).get("login"),
                            published_at=created,
                            metadata={
                                "hunter": "Money",
                                "signal": "feature_request_candidate",
                                "repository": repo,
                                "comments": issue.get("comments"),
                                "reactions": (issue.get("reactions") or {}).get("total_count"),
                                "labels": [label["name"] for label in issue.get("labels", [])],
                                "coverage_scope": "New issues in open-source MSP tools",
                                "evidence_limit": "Issue text only; the author may not be an MSP.",
                            },
                        )
                    )
                except (KeyError, TypeError, ValueError, ValidationError):
                    result.errors += 1
        return result
