import uuid
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.collectors.base import CollectionResult
from app.collectors.normalize import canonical_url, content_hash
from app.collectors.registry import build_collector
from app.models import RawItem, Source, SourceSnapshot
from app.sources.catalog import CATALOG


class IngestionSummary(BaseModel):
    source: str
    fetched: int = 0
    inserted: int = 0
    duplicates: int = 0
    skipped: int = 0
    errors: int = 0
    disabled: bool = False
    reason: str | None = None


def seed_sources(session: Session) -> None:
    for definition in CATALOG.values():
        session.execute(
            insert(Source)
            .values(
                id=uuid.uuid4(),
                name=definition.name,
                base_url=definition.url,
                collection_method=definition.method,
                source_type=definition.source_type,
                enabled=definition.availability == "implemented",
            )
            .on_conflict_do_update(
                index_elements=[Source.name], set_={"collection_method": definition.method}
            )
        )
    session.commit()


def get_source(session: Session, key: str) -> Source:
    source = session.scalar(select(Source).where(Source.name == CATALOG[key].name))
    if source is None:
        raise ValueError("Source is not seeded; run seed-sources first")
    return source


def persist_result(session: Session, source: Source, result: CollectionResult) -> IngestionSummary:
    summary = IngestionSummary(
        source=source.name, fetched=len(result.items), skipped=result.skipped, errors=result.errors
    )
    for item in result.items:
        url = canonical_url(item.url)
        statement = (
            insert(RawItem)
            .values(
                id=uuid.uuid4(),
                source_id=source.id,
                external_id=item.external_id,
                url=url,
                title=item.title,
                content=item.content,
                author=item.author,
                published_at=item.published_at,
                metadata_=item.metadata,
                content_hash=content_hash(item.title, item.content, url),
            )
            .on_conflict_do_nothing()
            .returning(RawItem.id)
        )
        if session.scalar(statement) is None:
            summary.duplicates += 1
        else:
            summary.inserted += 1
    if result.snapshot is not None:
        snapshot = result.snapshot
        session.add(
            SourceSnapshot(
                source_id=source.id,
                captured_at=datetime.fromisoformat(snapshot["captured_at"]),
                country=snapshot["country"],
                surface=snapshot["surface"],
                payload=snapshot,
            )
        )
    source.last_checked_at = datetime.now(UTC)
    # The caller commits: a task's evidence and its result must land together.
    session.flush()
    return summary


async def collect_source(session, client, key, context, *, research_context=None, search=None):
    definition = CATALOG[key]
    if definition.purpose == "research" and not (research_context or "").strip():
        return IngestionSummary(source=definition.name, skipped=1, reason="research_only")
    if definition.availability != "implemented":
        return IngestionSummary(source=definition.name, skipped=1, reason="adapter_not_implemented")
    source = get_source(session, key)
    if not source.enabled:
        return IngestionSummary(source=source.name, disabled=True)
    collector = build_collector(key, client, search)
    result = await collector.collect(context)
    return persist_result(session, source, result)
