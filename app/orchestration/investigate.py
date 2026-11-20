"""Stage two of staged collection: look closer at a few entities the charts surfaced.

A chart entry is a name and a rank. That is not evidence, so nothing useful can be
extracted from it. This step fetches the public detail record for selected apps, which
does carry text, prices, ratings and dates worth quoting. Charts first, entities second,
bounded both times: no crawling of everything on a list.
"""

import json
import logging
import uuid

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.collectors.http import fetch
from app.collectors.normalize import content_hash
from app.models import RawItem, Run, Task
from app.orchestration.queue import enqueue
from app.services.ingestion import get_source

logger = logging.getLogger(__name__)

INVESTIGATE = "investigate_entity"
INVESTIGATE_TIMEOUT_S = 45
DEFAULT_LIMIT = 5
MAX_DESCRIPTION_CHARS = 4000
LOOKUP = "https://itunes.apple.com/lookup"


def plan_investigating(session: Session, run: Run) -> None:
    """Pick chart apps that have never been looked at, newest first, within the limit."""
    params = run.params or {}
    limit = params.get("investigate_limit", DEFAULT_LIMIT)
    if not limit:
        return
    source = get_source(session, "app-store")
    already = exists().where(
        Task.key == func.concat("investigate:app:", RawItem.external_id),
    )
    items = session.scalars(
        select(RawItem.external_id)
        .where(RawItem.source_id == source.id, RawItem.external_id.is_not(None), ~already)
        .where(RawItem.external_id.not_like("app-details:%"))
        .order_by(RawItem.fetched_at.desc())
        .limit(limit)
    )
    for external_id in items:
        country, _, entity = external_id.partition(":")
        app_id = entity.rpartition(":")[2]
        enqueue(
            session,
            run,
            kind=INVESTIGATE,
            key=f"investigate:app:{external_id}",
            input={"source": "app-store", "country": country, "app_id": app_id},
            timeout_s=INVESTIGATE_TIMEOUT_S,
        )


def evidence_text(details: dict) -> str:
    """Only what the record states, with the numbers kept next to their labels."""
    facts = [
        f"Price: {details.get('formattedPrice', 'unknown')}",
        f"Rating: {details.get('averageUserRating', 'unknown')} from "
        f"{details.get('userRatingCount', 0)} ratings",
        f"Genres: {', '.join(details.get('genres', [])) or 'unknown'}",
        f"Released {str(details.get('releaseDate', ''))[:10] or 'unknown'}",
        f"Updated {str(details.get('currentVersionReleaseDate', ''))[:10] or 'unknown'}",
        f"Version {details.get('version', 'unknown')}",
        f"Seller: {details.get('sellerName', 'unknown')}",
    ]
    description = (details.get("description") or "")[:MAX_DESCRIPTION_CHARS]
    return f"{description}\n\n{' · '.join(facts)}"


def investigate_handler(client):
    """Bind the HTTP client; one bounded request per entity, no link following."""

    async def handle(session: Session, task: Task) -> dict:
        country = task.input["country"]
        app_id = task.input["app_id"]
        url = f"{LOOKUP}?id={app_id}&country={country.lower()}"
        payload = json.loads(await fetch(client, url))
        results = payload.get("results") or []
        if not results:
            logger.info("No public details for app=%s country=%s", app_id, country)
            return {"details": 0}
        details = results[0]
        source = get_source(session, task.input["source"])
        title = f"{details.get('trackName', app_id)} — App Store details"
        content = evidence_text(details)
        session.add(
            RawItem(
                id=uuid.uuid4(),
                source_id=source.id,
                external_id=f"app-details:{country}:{app_id}",
                url=url,
                title=title,
                content=content,
                content_hash=content_hash(title, content, url),
                metadata_={
                    "app_id": app_id,
                    "country": country,
                    "app_url": details.get("trackViewUrl"),
                    "rating_count": details.get("userRatingCount"),
                    "average_rating": details.get("averageUserRating"),
                    "price": details.get("formattedPrice"),
                    "updated": details.get("currentVersionReleaseDate"),
                    "released": details.get("releaseDate"),
                    "evidence": "itunes lookup record",
                    "limitation": "Publisher-supplied record; ratings are cumulative, not growth.",
                },
            )
        )
        return {"details": 1}

    return handle
