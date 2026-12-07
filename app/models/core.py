import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdentityMixin, TimestampMixin


class Source(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint("quality_score BETWEEN 0 AND 10", name="quality_score_range"),
        CheckConstraint("signal_score BETWEEN 0 AND 10", name="signal_score_range"),
    )
    name: Mapped[str] = mapped_column(String(200), unique=True)
    source_type: Mapped[str] = mapped_column(String(50))
    base_url: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    collection_method: Mapped[str] = mapped_column(String(30))
    default_frequency: Mapped[str] = mapped_column(String(50), server_default="daily")
    topics: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    quality_score: Mapped[float | None] = mapped_column(Float)
    signal_score: Mapped[float | None] = mapped_column(Float)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SourceQuery(IdentityMixin, Base):
    __tablename__ = "source_queries"
    __table_args__ = (
        UniqueConstraint("id", "source_id"),
        CheckConstraint("weight >= 0", name="weight_nonnegative"),
        CheckConstraint(
            "runs >= 0 AND observations_generated >= 0 AND interesting_observations >= 0 "
            "AND opportunities_generated >= 0 AND positive_feedback_count >= 0 "
            "AND negative_feedback_count >= 0",
            name="counters_nonnegative",
        ),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    query: Mapped[str] = mapped_column(Text)
    query_family: Mapped[str] = mapped_column(String(80))
    topics: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    weight: Mapped[float] = mapped_column(Float, server_default="1")
    runs: Mapped[int] = mapped_column(Integer, server_default="0")
    observations_generated: Mapped[int] = mapped_column(Integer, server_default="0")
    interesting_observations: Mapped[int] = mapped_column(Integer, server_default="0")
    opportunities_generated: Mapped[int] = mapped_column(Integer, server_default="0")
    positive_feedback_count: Mapped[int] = mapped_column(Integer, server_default="0")
    negative_feedback_count: Mapped[int] = mapped_column(Integer, server_default="0")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RawItem(IdentityMixin, Base):
    __tablename__ = "raw_items"
    __table_args__ = (
        UniqueConstraint("id", "source_id"),
        UniqueConstraint("source_id", "external_id"),
        UniqueConstraint("url"),
        UniqueConstraint("content_hash"),
        ForeignKeyConstraint(
            ["source_query_id", "source_id"], ["source_queries.id", "source_queries.source_id"]
        ),
        CheckConstraint("length(content_hash) = 64", name="sha256_length"),
        CheckConstraint(
            "processing_status IN ('pending', 'processing', 'processed', 'failed')",
            name="processing_status_values",
        ),
    )
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    source_query_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    external_id: Mapped[str | None] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    processing_status: Mapped[str] = mapped_column(String(30), server_default="pending", index=True)


class Observation(IdentityMixin, Base):
    __tablename__ = "observations"
    __table_args__ = (
        ForeignKeyConstraint(["raw_item_id", "source_id"], ["raw_items.id", "raw_items.source_id"]),
        UniqueConstraint("raw_item_id", "prompt_version", "ordinal"),
        *(
            CheckConstraint(f"{name} BETWEEN 0 AND 10", name=f"{name}_range")
            for name in [
                "novelty_score",
                "commercial_signal_score",
                "change_score",
                "weirdness_score",
                "confidence_score",
            ]
        ),
    )
    raw_item_id: Mapped[uuid.UUID] = mapped_column(index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    observation_type: Mapped[str] = mapped_column(String(50), index=True)
    topics: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    why_interesting: Mapped[str] = mapped_column(Text)
    novelty_score: Mapped[float] = mapped_column(Float)
    commercial_signal_score: Mapped[float] = mapped_column(Float)
    change_score: Mapped[float] = mapped_column(Float)
    weirdness_score: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    evidence_quote: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(String(80))
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column()
    ordinal: Mapped[int] = mapped_column(Integer, server_default="0")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    considered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SourceSnapshot(IdentityMixin, Base):
    __tablename__ = "source_snapshots"
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id"), index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    country: Mapped[str] = mapped_column(String(2))
    surface: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class CollectionRun(IdentityMixin, Base):
    __tablename__ = "collection_runs"
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30))
    trigger: Mapped[str] = mapped_column(String(20))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)


class Opportunity(IdentityMixin, TimestampMixin, Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        CheckConstraint(
            "status IN ('candidate', 'researching', 'promising', 'validating', 'build', "
            "'rejected', 'parked', 'screened_out')",
            name="status_values",
        ),
    )
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), server_default="candidate", index=True)
    opportunity_type: Mapped[str] = mapped_column(String(40))
    target_user: Mapped[str] = mapped_column(Text)
    problem_or_behavior: Mapped[str] = mapped_column(Text)
    proposed_mechanism: Mapped[str] = mapped_column(Text)
    why_now: Mapped[str] = mapped_column(Text)
    distribution_hypothesis: Mapped[str] = mapped_column(Text)
    monetization_hypothesis: Mapped[str] = mapped_column(Text)
    time_to_test: Mapped[str] = mapped_column(Text)
    prompt_version: Mapped[str] = mapped_column(String(80))
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column()


class OpportunityObservation(Base):
    __tablename__ = "opportunity_observations"
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    observation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("observations.id"), primary_key=True, index=True
    )
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OpportunityFeedback(IdentityMixin, Base):
    __tablename__ = "opportunity_feedback"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('interesting', 'not_interesting', 'park')", name="verdict_values"
        ),
    )
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    verdict: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResearchQuestion(IdentityMixin, Base):
    __tablename__ = "research_questions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'answered', 'inconclusive', 'failed')", name="status_values"
        ),
        CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="confidence_values",
        ),
    )
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    question_type: Mapped[str] = mapped_column(String(30))
    question: Mapped[str] = mapped_column(Text)
    queries: Mapped[list[str]] = mapped_column(JSONB, server_default="[]")
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    finding: Mapped[str] = mapped_column(Text, server_default="")
    confidence: Mapped[str | None] = mapped_column(String(10))
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    prompt_version: Mapped[str] = mapped_column(String(80))
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OpportunityCheck(IdentityMixin, Base):
    __tablename__ = "opportunity_checks"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('passed', 'screened_out', 'unchecked')", name="outcome_values"
        ),
        CheckConstraint("crowded_verdict IN ('pass', 'fail', 'unsure')", name="crowded_values"),
        CheckConstraint("doable_verdict IN ('pass', 'fail', 'unsure')", name="doable_values"),
    )
    opportunity_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), unique=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column()
    prompt_version: Mapped[str] = mapped_column(String(80))
    llm_call_id: Mapped[uuid.UUID | None] = mapped_column()
    outcome: Mapped[str] = mapped_column(String(20))
    crowded_verdict: Mapped[str] = mapped_column(String(10))
    crowded_reason: Mapped[str] = mapped_column(Text, server_default="")
    doable_verdict: Mapped[str] = mapped_column(String(10))
    doable_reason: Mapped[str] = mapped_column(Text, server_default="")
    competitors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    list_articles: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    blockers: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    overridden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
