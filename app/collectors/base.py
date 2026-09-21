from datetime import datetime
from typing import Any, Protocol

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class CollectionContext(BaseModel):
    country: str = Field(default="US", pattern=r"^[A-Za-z]{2}$")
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
    snapshot: dict[str, Any] | None = None
    items: list[CollectedItem] = Field(default_factory=list)
    skipped: int = 0
    errors: int = 0


class Collector(Protocol):
    async def collect(self, context: CollectionContext) -> CollectionResult: ...
