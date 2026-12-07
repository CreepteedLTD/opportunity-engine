"""Bounded public chart surfaces; no per-app follow-up requests."""

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from app.collectors.base import CollectedItem, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url, plain_text

# Top-grossing ranks show what people already pay for; the overall free chart was all
# household brands and gave the extractor nothing to work with.
CATEGORIES = {"Business": 6000, "Finance": 6015, "Productivity": 6007, "Utilities": 6002}
DESCRIPTION_CHARS = 1500


class AttentionCollector:
    def __init__(self, client, key):
        self.client, self.key = client, key

    async def collect(self, context):
        country = context.country.upper()
        limit = min(context.max_results, 50)
        now = datetime.now(UTC)
        entries = []
        errors = 0
        if self.key == "app-store":
            url = None
            updated = None
            for category, genre in CATEGORIES.items():
                url = (
                    f"https://itunes.apple.com/{country.lower()}/rss/"
                    f"topgrossingapplications/limit={limit}/genre={genre}/json"
                )
                feed = json.loads(await fetch(self.client, url)).get("feed")
                if not isinstance(feed, dict) or not isinstance(feed.get("entry"), list):
                    errors += 1
                    continue
                updated = updated or (feed.get("updated") or {}).get("label")
                for rank, entry in enumerate(feed["entry"][:limit], 1):
                    try:
                        title = entry["im:name"]["label"].strip()
                        app_id = entry["id"]["attributes"]["im:id"]
                        if not title or not app_id:
                            raise ValueError()
                        entries.append(
                            dict(
                                entity_id=f"{genre}:{app_id}",
                                title=title,
                                url=canonical_url(entry["id"]["label"].split("?")[0]),
                                rank=rank,
                                category=category,
                                developer=(entry.get("im:artist") or {}).get("label"),
                                description=plain_text(
                                    (entry.get("summary") or {}).get("label", "")
                                )[:DESCRIPTION_CHARS],
                                traffic=None,
                                published_at=None,
                            )
                        )
                    except (KeyError, TypeError, ValueError, AttributeError):
                        errors += 1
            if not entries:
                raise FetchError("No category chart could be read")
            url = f"https://itunes.apple.com/{country.lower()}/rss/topgrossingapplications"
            surface = "category-top-grossing"
        else:
            url = f"https://trends.google.com/trending/rss?geo={country}"
            payload = await fetch(self.client, url)
            if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
                raise FetchError("Unsupported XML declarations")
            root = ET.fromstring(payload)
            channel = root.find("channel")
            if root.tag != "rss" or channel is None:
                raise FetchError("Unexpected trend response")
            updated = None
            for entry in channel.findall("item")[:limit]:
                try:
                    title = (entry.findtext("title") or "").strip()
                    published = parsedate_to_datetime(entry.findtext("pubDate"))
                    if not title or published.tzinfo is None:
                        raise ValueError()
                    entity = hashlib.sha256(title.casefold().encode()).hexdigest()
                    traffic = next(
                        (e.text for e in entry if e.tag.endswith("}approx_traffic")), None
                    )
                    entries.append(
                        dict(
                            entity_id=entity,
                            title=title,
                            url="https://trends.google.com/trends/explore?"
                            + urlencode({"geo": country, "q": title}),
                            rank=None,
                            traffic=traffic,
                            published_at=published.isoformat(),
                        )
                    )
                except (ValueError, TypeError, AttributeError):
                    errors += 1
            surface = "trending-now-rss"
        if errors and not entries:
            raise FetchError("No valid surface entries")
        snapshot = dict(
            country=country,
            surface=surface,
            limit=limit,
            captured_at=now.isoformat(),
            upstream_updated=updated,
            evidence_url=url,
            complete=errors == 0,
            entries=entries,
        )
        items = [
            CollectedItem(
                external_id=f"{country}:{e['entity_id']}",
                url=e["url"],
                title=e["title"],
                published_at=now,
                content=(
                    f"{e['title']} by {e['developer'] or 'unknown developer'} is "
                    f"#{e['rank']} by revenue among {e['category']} apps "
                    f"in the {country} App Store.\n{e['description']}"
                    if e["rank"]
                    else f"{e['title']} · {country} trending search. "
                    f"Reported traffic: {e['traffic'] or 'unknown'}."
                ),
                metadata={
                    "snapshot_evidence": snapshot["evidence_url"],
                    "country": country,
                    "surface": surface,
                    "captured_at": now.isoformat(),
                    "timestamp_kind": "collection_time",
                },
            )
            for e in entries
        ]
        return CollectionResult(items=items, errors=errors, snapshot=snapshot)
