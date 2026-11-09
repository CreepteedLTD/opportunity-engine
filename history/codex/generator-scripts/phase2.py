from pathlib import Path
p=Path('outputs/opportunity-engine')
def w(n,s):
 f=p/n;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(s.lstrip('\n'))
f=p/'pyproject.toml';s=f.read_text().replace('Phase 1 foundation','initial collection pipeline').replace('dependencies = [','dependencies = [\n  "httpx>=0.28,<1", "feedparser>=6.0,<7",').replace('"pytest>=8,<10", "httpx>=0.28,<1",','"pytest>=8,<10",');f.write_text(s)
w('app/collectors/base.py','''
from datetime import datetime
from typing import Any, Protocol

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class CollectionContext(BaseModel):
    since: AwareDatetime
    until: AwareDatetime
    queries: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    max_results: int = Field(default=50, ge=1, le=200)

    @model_validator(mode="after")
    def ordered_window(self):
        if self.since > self.until:
            raise ValueError("since must not be after until")
        return self

    def includes(self, published_at: datetime) -> bool:
        return self.since <= published_at <= self.until


class CollectedItem(BaseModel):
    external_id: str | None = Field(default=None, max_length=255)
    url: str
    title: str = Field(min_length=1)
    content: str
    author: str | None = None
    published_at: AwareDatetime
    metadata: dict[str, Any] = Field(default_factory=dict)


class CollectionResult(BaseModel):
    items: list[CollectedItem] = Field(default_factory=list)
    skipped: int = 0
    errors: int = 0


class Collector(Protocol):
    async def collect(self, context: CollectionContext) -> CollectionResult: ...
''')
w('app/collectors/normalize.py','''
import hashlib
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import unquote_plus, urlsplit, urlunsplit


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "br", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return " ".join("".join(parser.parts).split())


def canonical_url(value: str) -> str:
    url = urlsplit(value.strip())
    if url.scheme.lower() not in {"http", "https"} or not url.hostname:
        raise ValueError("Expected an absolute HTTP(S) URL")
    if url.username or url.password:
        raise ValueError("URLs must not contain credentials")
    host = url.hostname.lower().encode("idna").decode("ascii")
    if ":" in host:
        host = f"[{host}]"
    port = url.port
    scheme = url.scheme.lower()
    if port is not None and (scheme, port) not in {("http", 80), ("https", 443)}:
        host += f":{port}"
    # Preserve meaningful parameters, their order/encoding, path case and trailing slashes.
    query = "&".join(
        part for part in url.query.split("&") if part and not (
            unquote_plus(part.split("=", 1)[0]).lower().startswith("utm_")
            or unquote_plus(part.split("=", 1)[0]).lower() in {"fbclid", "gclid"}
        )
    )
    return urlunsplit((scheme, host, url.path or "/", query, ""))


def content_hash(title: str, content: str, url: str) -> str:
    def normalized(value):
        return re.sub(r"\\s+", " ", unicodedata.normalize("NFKC", value)).strip()
    # Empty-body link posts must not all collide, or collide just on a generic title.
    material = normalized(content) or f"{normalized(title)}\\n{canonical_url(url)}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()
''')
w('app/collectors/http.py','''
import asyncio

import httpx


class FetchError(Exception):
    """Public error deliberately excludes remote content and URLs."""


async def fetch(client: httpx.AsyncClient, url: str, max_bytes: int = 2_000_000) -> bytes:
    for attempt in range(3):
        try:
            async with client.stream("GET", url, follow_redirects=True) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < 2:
                        await asyncio.sleep(0.25 * 2**attempt)
                        continue
                response.raise_for_status()
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes:
                        raise FetchError("Response exceeds size limit")
                return bytes(chunks)
        except httpx.TransportError:
            if attempt == 2:
                raise FetchError("Source transport failed") from None
            await asyncio.sleep(0.25 * 2**attempt)
        except httpx.HTTPStatusError:
            raise FetchError("Source returned an unsuccessful status") from None
    raise FetchError("Source retries exhausted")
''')
w('app/collectors/hacker_news.py','''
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
        for item_id in candidates[:context.max_results * 3]:
            if len(result.items) >= context.max_results:
                break
            try:
                item = json.loads(await fetch(self.client, f"{API}/item/{item_id}.json"))
                if not item or item.get("dead") or item.get("deleted") or item.get("type") != "story":
                    result.skipped += 1
                    continue
                published = datetime.fromtimestamp(item["time"], UTC)
                if not context.includes(published):
                    result.skipped += 1
                    continue
                discussion = f"https://news.ycombinator.com/item?id={item_id}"
                result.items.append(CollectedItem(
                    external_id=str(item_id), url=canonical_url(item.get("url") or discussion),
                    title=plain_text(item["title"]), content=plain_text(item.get("text", "")),
                    author=item.get("by"), published_at=published,
                    metadata={"score": item.get("score", 0),
                              "comments": item.get("descendants", 0), "discussion_url": discussion},
                ))
            except (FetchError, ValueError, KeyError, TypeError, AttributeError,
                    OverflowError, OSError, ValidationError):
                result.errors += 1
        return result
''')
w('app/collectors/rss.py','''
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
    def __init__(self, client: httpx.AsyncClient, feed_url: str):
        self.client = client
        self.feed_url = feed_url

    async def collect(self, context: CollectionContext) -> CollectionResult:
        feed = feedparser.parse(await fetch(self.client, self.feed_url))
        if not feed.version or (feed.bozo and not feed.entries):
            raise FetchError("Invalid RSS/Atom feed")
        result = CollectionResult(errors=int(bool(feed.bozo)))
        for entry in feed.entries:
            if len(result.items) >= context.max_results:
                break
            try:
                date = entry.get("published_parsed") or entry.get("updated_parsed")
                if date is None:
                    result.skipped += 1
                    continue
                published = datetime.fromtimestamp(timegm(date), UTC)
                if not context.includes(published):
                    result.skipped += 1
                    continue
                body = " ".join(part.value for part in entry.get("content", []))
                result.items.append(CollectedItem(
                    external_id=entry.get("id"),
                    url=canonical_url(urljoin(self.feed_url, entry["link"])),
                    title=plain_text(entry["title"]),
                    content=plain_text(body or entry.get("summary", "")),
                    author=entry.get("author"), published_at=published,
                    metadata={"feed_url": self.feed_url},
                ))
            except (ValueError, KeyError, TypeError, OverflowError, ValidationError):
                result.errors += 1
        return result
''')
w('app/sources/catalog.py','''
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceDefinition:
    name: str
    url: str
    method: str
    source_type: str


CATALOG = {
    "hn": SourceDefinition("Hacker News", "https://news.ycombinator.com", "api", "developer"),
    "techcrunch": SourceDefinition("TechCrunch", "https://techcrunch.com/feed/", "rss", "news"),
    "verge": SourceDefinition("The Verge", "https://www.theverge.com/rss/index.xml", "rss", "news"),
    "ars": SourceDefinition("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index",
                            "rss", "news"),
}
''')
w('app/services/ingestion.py','''
import uuid
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.collectors.base import CollectionResult
from app.collectors.normalize import canonical_url, content_hash
from app.models import RawItem, Source
from app.sources.catalog import CATALOG


class IngestionSummary(BaseModel):
    source: str
    fetched: int = 0
    inserted: int = 0
    duplicates: int = 0
    skipped: int = 0
    errors: int = 0
    disabled: bool = False


def seed_sources(session: Session) -> None:
    for definition in CATALOG.values():
        session.execute(insert(Source).values(
            id=uuid.uuid4(), name=definition.name, base_url=definition.url,
            collection_method=definition.method, source_type=definition.source_type,
        ).on_conflict_do_nothing(index_elements=[Source.name]))
    session.commit()


def get_source(session: Session, key: str) -> Source:
    source = session.scalar(select(Source).where(Source.name == CATALOG[key].name))
    if source is None:
        raise ValueError("Source is not seeded; run seed-sources first")
    return source


def persist_result(session: Session, source: Source, result: CollectionResult) -> IngestionSummary:
    summary = IngestionSummary(source=source.name, fetched=len(result.items),
                               skipped=result.skipped, errors=result.errors)
    for item in result.items:
        url = canonical_url(item.url)
        statement = insert(RawItem).values(
            id=uuid.uuid4(), source_id=source.id, external_id=item.external_id,
            url=url, title=item.title, content=item.content, author=item.author,
            published_at=item.published_at, metadata=item.metadata,
            content_hash=content_hash(item.title, item.content, url),
        ).on_conflict_do_nothing().returning(RawItem.id)
        if session.scalar(statement) is None:
            summary.duplicates += 1
        else:
            summary.inserted += 1
    source.last_checked_at = datetime.now(UTC)
    session.commit()
    return summary
''')
w('app/jobs/collect.py','''
import argparse
import asyncio
import json
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.orm import Session

from app.collectors.base import CollectionContext
from app.collectors.hacker_news import HackerNewsCollector
from app.collectors.rss import RSSCollector
from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging
from app.services.ingestion import IngestionSummary, get_source, persist_result, seed_sources
from app.sources.catalog import CATALOG


async def collect_source(session, client, key, context):
    source = get_source(session, key)
    if not source.enabled:
        return IngestionSummary(source=source.name, disabled=True)
    collector = (HackerNewsCollector(client) if key == "hn"
                 else RSSCollector(client, CATALOG[key].url))
    result = await collector.collect(context)
    return persist_result(session, source, result)


async def run(args, settings):
    engine = build_engine(settings)
    try:
        if args.command == "seed-sources":
            with Session(engine) as session:
                seed_sources(session)
            print(json.dumps({"seeded": list(CATALOG)}))
            return 0
        now = datetime.now(UTC)
        context = CollectionContext(since=now - timedelta(hours=args.hours), until=now,
                                    max_results=args.limit, queries=args.hn_modes)
        summaries = []
        async with httpx.AsyncClient(timeout=10, max_redirects=5,
                                     headers={"User-Agent": "OpportunityEngine/0.1"}) as client:
            for key in args.sources:
                with Session(engine) as session:
                    try:
                        summary = await collect_source(session, client, key, context)
                    except Exception as exc:
                        session.rollback()
                        logging.getLogger(__name__).error(
                            "Collection failed source=%s error_type=%s", key, type(exc).__name__
                        )
                        summary = IngestionSummary(source=CATALOG[key].name, errors=1)
                    summaries.append(summary.model_dump())
        print(json.dumps(summaries))
        return int(any(summary["errors"] for summary in summaries))
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Manual source collection; no LLM calls")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-sources")
    collect = sub.add_parser("collect")
    collect.add_argument("--sources", nargs="+", choices=CATALOG, default=list(CATALOG))
    collect.add_argument("--hours", type=int, default=48)
    collect.add_argument("--limit", type=int, default=50)
    collect.add_argument("--hn-modes", nargs="+", choices=["top", "new", "show", "ask"],
                         default=["top", "new", "show"])
    args = parser.parse_args()
    if args.command == "collect" and (not 1 <= args.limit <= 200 or not 1 <= args.hours <= 168):
        parser.error("limit must be 1–200 and hours must be 1–168")
    settings = Settings()
    configure_logging(settings.log_level)
    # HTTP client logging can expose remote query strings; use collection summaries instead.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    raise SystemExit(asyncio.run(run(args, settings)))


if __name__ == "__main__":
    main()
''')
