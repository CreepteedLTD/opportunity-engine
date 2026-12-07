import httpx

from app.collectors.attention import AttentionCollector
from app.collectors.base import Collector
from app.collectors.changes import MarketChangesCollector
from app.collectors.founders import FounderStoriesCollector
from app.collectors.github import GitHubReleasesCollector
from app.collectors.github_issues import GitHubIssuesCollector
from app.collectors.hacker_news import HackerNewsCollector
from app.collectors.msp import msp_collector
from app.collectors.reddit_api import msp_reddit
from app.collectors.rss import RSSCollector
from app.collectors.search import product_hunt, reddit
from app.config import Settings
from app.sources.catalog import CATALOG


def build_collector(key: str, client: httpx.AsyncClient, search=None) -> Collector:
    definition = CATALOG[key]
    if key == "msp-github":
        return GitHubIssuesCollector(client, definition.repositories)
    if key == "msp-reddit":
        return msp_reddit(client, Settings())
    if key.startswith("msp-"):
        return msp_collector(key, search)
    if key in {"google-trends", "app-store"}:
        return AttentionCollector(client, key)
    if key == "market-changes":
        return MarketChangesCollector(client, search)
    if key == "reddit":
        return reddit(search)
    if key == "product-hunt":
        return product_hunt(search)
    if key == "founder-stories":
        return FounderStoriesCollector(client)
    if key == "hn":
        return HackerNewsCollector(client)
    if definition.repositories:
        return GitHubReleasesCollector(client, definition.repositories)
    if definition.method == "rss":
        return RSSCollector(client, definition.url)
    raise ValueError(f"No collector registered for {key}")
