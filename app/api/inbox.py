import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, StrictBool
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_session
from app.models import RawItem, Source
from app.sources.catalog import coverage

router = APIRouter(prefix="/api", tags=["inbox"])
DB = Annotated[Session, Depends(get_session)]


class ItemSummary(BaseModel):
    id: uuid.UUID
    source: str
    title: str
    url: str
    author: str | None
    published_at: datetime | None
    fetched_at: datetime
    excerpt: str


class ItemDetail(ItemSummary):
    content: str
    metadata: dict


class ItemPage(BaseModel):
    items: list[ItemSummary]
    total: int
    page: int
    page_size: int


class SourceSummary(BaseModel):
    id: uuid.UUID
    name: str
    count: int
    enabled: bool
    last_checked_at: datetime | None
    key: str | None
    purpose: str
    availability: str
    access_note: str
    hunters: list[str]
    surface: str
    collection_method: str


def summary(item, source):
    return dict(
        id=item.id,
        source=source,
        title=item.title,
        url=item.url,
        author=item.author,
        published_at=item.published_at,
        fetched_at=item.fetched_at,
        excerpt=item.content[:240],
    )


@router.get("/sources", response_model=list[SourceSummary])
def sources(session: DB):
    try:
        rows = session.execute(
            select(Source, func.count(RawItem.id))
            .outerjoin(RawItem, RawItem.source_id == Source.id)
            .group_by(Source.id)
            .order_by(Source.name)
        ).all()
        return [
            SourceSummary(
                id=s.id,
                name=s.name,
                count=count,
                enabled=s.enabled,
                last_checked_at=s.last_checked_at,
                collection_method=s.collection_method,
                **coverage(s.name),
            )
            for s, count in rows
        ]
    except SQLAlchemyError:
        raise HTTPException(
            503, "The inbox is temporarily unavailable. Please try again."
        ) from None


@router.get("/items", response_model=ItemPage)
def items(
    session: DB,
    q: str = Query(default="", max_length=200),
    source: uuid.UUID | None = None,
    page: int = Query(default=1, ge=1, le=100000),
    page_size: int = Query(default=20, ge=1, le=100),
):
    conditions = []
    if q.strip():
        conditions.append(
            or_(
                RawItem.title.icontains(q.strip(), autoescape=True),
                RawItem.content.icontains(q.strip(), autoescape=True),
            )
        )
    if source:
        conditions.append(RawItem.source_id == source)
    try:
        total = session.scalar(select(func.count()).select_from(RawItem).where(*conditions))
        rows = session.execute(
            select(RawItem, Source.name)
            .join(Source, Source.id == RawItem.source_id)
            .where(*conditions)
            .order_by(RawItem.fetched_at.desc(), RawItem.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return ItemPage(
            items=[ItemSummary(**summary(item, name)) for item, name in rows],
            total=total,
            page=page,
            page_size=page_size,
        )
    except SQLAlchemyError:
        raise HTTPException(
            503, "The inbox is temporarily unavailable. Please try again."
        ) from None


@router.get("/items/{item_id}", response_model=ItemDetail)
def item_detail(item_id: uuid.UUID, session: DB):
    try:
        row = session.execute(
            select(RawItem, Source.name)
            .join(Source, Source.id == RawItem.source_id)
            .where(RawItem.id == item_id)
        ).first()
    except SQLAlchemyError:
        raise HTTPException(
            503, "The inbox is temporarily unavailable. Please try again."
        ) from None
    if row is None:
        raise HTTPException(404, "Item not found")
    item, name = row
    return ItemDetail(**summary(item, name), content=item.content, metadata=item.metadata_)


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


@router.patch("/sources/{source_id}", response_model=SourceUpdate)
def update_source(
    source_id: uuid.UUID,
    update: SourceUpdate,
    session: DB,
    x_requested_with: Annotated[str | None, Header()] = None,
):
    # A custom header prevents cross-origin browser form writes. No CORS is enabled.
    if x_requested_with != "OpportunityEngine":
        raise HTTPException(403, "A same-origin application request is required.")
    try:
        source = session.get(Source, source_id)
        if source is None:
            raise HTTPException(404, "Source not found")
        if update.enabled and coverage(source.name)["availability"] != "implemented":
            raise HTTPException(409, "This source has no implemented collector yet.")
        source.enabled = update.enabled
        session.commit()
        return update
    except SQLAlchemyError:
        session.rollback()
        raise HTTPException(503, "Source settings could not be saved. Please try again.") from None


@router.get("/snapshots")
def snapshots(session: DB, source: uuid.UUID | None = None):
    from app.models import SourceSnapshot

    query = select(SourceSnapshot, Source.name).join(Source, Source.id == SourceSnapshot.source_id)
    if source:
        query = query.where(SourceSnapshot.source_id == source)
    try:
        rows = session.execute(query.order_by(SourceSnapshot.captured_at.desc()).limit(20)).all()
        result = []
        for snapshot, name in rows:
            previous = session.scalar(
                select(SourceSnapshot)
                .where(
                    SourceSnapshot.source_id == snapshot.source_id,
                    SourceSnapshot.country == snapshot.country,
                    SourceSnapshot.surface == snapshot.surface,
                    SourceSnapshot.captured_at < snapshot.captured_at,
                    SourceSnapshot.payload["limit"].as_integer() == snapshot.payload["limit"],
                    SourceSnapshot.payload["complete"].as_boolean().is_(True),
                )
                .order_by(SourceSnapshot.captured_at.desc())
                .limit(1)
            )
            comparable = previous is not None and snapshot.payload["complete"]
            prior = {e["entity_id"]: e for e in previous.payload["entries"]} if comparable else {}
            entries = []
            for entry in snapshot.payload["entries"]:
                old = prior.get(entry["entity_id"])
                entries.append(
                    {
                        **entry,
                        "rank_change": old["rank"] - entry["rank"]
                        if old and old["rank"] is not None and entry["rank"] is not None
                        else None,
                        "absent_previously": comparable and old is None,
                    }
                )
            result.append(
                dict(
                    id=snapshot.id,
                    source=name,
                    **{**snapshot.payload, "entries": entries},
                    previous_at=previous.captured_at if comparable else None,
                )
            )
        return result
    except SQLAlchemyError:
        raise HTTPException(503, "Snapshot history is temporarily unavailable.") from None
