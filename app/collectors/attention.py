"""One bounded public surface per call; no entity follow-up requests."""

import hashlib
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from app.collectors.base import CollectedItem, CollectionResult
from app.collectors.http import FetchError, fetch
from app.collectors.normalize import canonical_url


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
            url = f"https://rss.marketingtools.apple.com/api/v2/{country.lower()}/apps/top-free/{limit}/apps.json"
            data = json.loads(await fetch(self.client, url))
            feed = data["feed"]
            if feed.get("country", "").upper() != country or not isinstance(
                feed.get("results"), list
            ):
                raise FetchError("Unexpected chart response")
            updated = feed.get("updated")
            for rank, entry in enumerate(feed["results"][:limit], 1):
                try:
                    title = entry["name"].strip()
                    entity = str(entry["id"])
                    if not title or not entity:
                        raise ValueError()
                    entries.append(
                        dict(
                            entity_id=entity,
                            title=title,
                            url=canonical_url(entry["url"]),
                            rank=rank,
                            traffic=None,
                            published_at=None,
                        )
                    )
                except (KeyError, TypeError, ValueError, AttributeError):
                    errors += 1
            surface = "overall-top-free"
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
                    f"{e['title']} · {country} {surface}: rank {e['rank']}."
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
