from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.runs import application_request
from app.collectors.base import CollectedItem, CollectionResult
from app.config import Settings
from app.database import get_session
from app.services.ingestion import get_source, persist_result

router = APIRouter(prefix="/api", tags=["import"])
DB = Annotated[Session, Depends(get_session)]


class ImportedPost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(default="", max_length=20_000)
    author: str | None = Field(default=None, max_length=100)
    published_at: AwareDatetime | None = None
    subreddit: str | None = Field(default=None, max_length=100)
    comments: int | None = None
    score: int | None = None


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["msp-browser-reddit"]
    items: list[ImportedPost] = Field(min_length=1, max_length=100)


class ImportResult(BaseModel):
    inserted: int
    skipped: int


def collected(post: ImportedPost) -> CollectedItem:
    return CollectedItem(
        url=post.url,
        title=post.title,
        content=post.content,
        author=post.author,
        published_at=post.published_at or datetime.now(UTC),
        metadata={
            "hunter": "Money",
            "signal": "community_pain_candidate",
            "origin": "browser",
            "subreddit": post.subreddit,
            "comments": post.comments,
            "score": post.score,
            "coverage_scope": "r/msp and r/sysadmin posts read in a browser on the owner's Mac",
            "evidence_limit": "Post text and top comments only. Votes are not verified reach.",
        },
    )


@router.post("/import", dependencies=[Depends(application_request)])
def import_items(body: ImportRequest, session: DB) -> ImportResult:
    """Store posts collected outside the worker; later stages treat them like any other."""
    if Settings().profile != "msp":
        raise HTTPException(404, "Not found")
    try:
        items = [collected(post) for post in body.items]
    except ValueError as exc:
        raise HTTPException(422, "Invalid item") from exc
    summary = persist_result(
        session, get_source(session, body.source), CollectionResult(items=items)
    )
    session.commit()
    return ImportResult(inserted=summary.inserted, skipped=summary.duplicates)
