"""initial core evidence schema

Revision ID: 7a43ea533227
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "7a43ea533227"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sources",
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source_type", sa.String(length=50), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("collection_method", sa.String(length=30), nullable=False),
        sa.Column(
            "default_frequency", sa.String(length=50), server_default="daily", nullable=False
        ),
        sa.Column(
            "topics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("quality_score", sa.Float(), nullable=True),
        sa.Column("signal_score", sa.Float(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "quality_score BETWEEN 0 AND 10", name=op.f("ck_sources_quality_score_range")
        ),
        sa.CheckConstraint(
            "signal_score BETWEEN 0 AND 10", name=op.f("ck_sources_signal_score_range")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
        sa.UniqueConstraint("name", name=op.f("uq_sources_name")),
    )
    op.create_table(
        "source_queries",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("query_family", sa.String(length=80), nullable=False),
        sa.Column(
            "topics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("weight", sa.Float(), server_default="1", nullable=False),
        sa.Column("runs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("observations_generated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("interesting_observations", sa.Integer(), server_default="0", nullable=False),
        sa.Column("opportunities_generated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("positive_feedback_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("negative_feedback_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "runs >= 0 AND observations_generated >= 0 AND interesting_observations >= 0 "
            "AND opportunities_generated >= 0 AND positive_feedback_count >= 0 "
            "AND negative_feedback_count >= 0",
            name=op.f("ck_source_queries_counters_nonnegative"),
        ),
        sa.CheckConstraint("weight >= 0", name=op.f("ck_source_queries_weight_nonnegative")),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_source_queries_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_queries")),
        sa.UniqueConstraint("id", "source_id", name=op.f("uq_source_queries_id")),
    )
    op.create_index(
        op.f("ix_source_queries_source_id"), "source_queries", ["source_id"], unique=False
    )
    op.create_table(
        "raw_items",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_query_id", sa.Uuid(), nullable=True),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("author", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "processing_status", sa.String(length=30), server_default="pending", nullable=False
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "processing_status IN ('pending', 'processing', 'processed', 'failed')",
            name=op.f("ck_raw_items_processing_status_values"),
        ),
        sa.CheckConstraint("length(content_hash) = 64", name=op.f("ck_raw_items_sha256_length")),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_raw_items_source_id_sources")
        ),
        sa.ForeignKeyConstraint(
            ["source_query_id", "source_id"],
            ["source_queries.id", "source_queries.source_id"],
            name=op.f("fk_raw_items_source_query_id_source_queries"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_raw_items")),
        sa.UniqueConstraint("content_hash", name=op.f("uq_raw_items_content_hash")),
        sa.UniqueConstraint("id", "source_id", name=op.f("uq_raw_items_id")),
        sa.UniqueConstraint("source_id", "external_id", name=op.f("uq_raw_items_source_id")),
        sa.UniqueConstraint("url", name=op.f("uq_raw_items_url")),
    )
    op.create_index(
        op.f("ix_raw_items_processing_status"), "raw_items", ["processing_status"], unique=False
    )
    op.create_index(op.f("ix_raw_items_source_id"), "raw_items", ["source_id"], unique=False)
    op.create_index(
        op.f("ix_raw_items_source_query_id"), "raw_items", ["source_query_id"], unique=False
    )
    op.create_table(
        "observations",
        sa.Column("raw_item_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("observation_type", sa.String(length=50), nullable=False),
        sa.Column(
            "topics",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("why_interesting", sa.Text(), nullable=False),
        sa.Column("novelty_score", sa.Float(), nullable=False),
        sa.Column("commercial_signal_score", sa.Float(), nullable=False),
        sa.Column("change_score", sa.Float(), nullable=False),
        sa.Column("weirdness_score", sa.Float(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("evidence_quote", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "change_score BETWEEN 0 AND 10", name=op.f("ck_observations_change_score_range")
        ),
        sa.CheckConstraint(
            "commercial_signal_score BETWEEN 0 AND 10",
            name=op.f("ck_observations_commercial_signal_score_range"),
        ),
        sa.CheckConstraint(
            "confidence_score BETWEEN 0 AND 10", name=op.f("ck_observations_confidence_score_range")
        ),
        sa.CheckConstraint(
            "novelty_score BETWEEN 0 AND 10", name=op.f("ck_observations_novelty_score_range")
        ),
        sa.CheckConstraint(
            "weirdness_score BETWEEN 0 AND 10", name=op.f("ck_observations_weirdness_score_range")
        ),
        sa.ForeignKeyConstraint(
            ["raw_item_id", "source_id"],
            ["raw_items.id", "raw_items.source_id"],
            name=op.f("fk_observations_raw_item_id_raw_items"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_observations_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_observations")),
    )
    op.create_index(
        op.f("ix_observations_observation_type"), "observations", ["observation_type"], unique=False
    )
    op.create_index(
        op.f("ix_observations_observed_at"), "observations", ["observed_at"], unique=False
    )
    op.create_index(
        op.f("ix_observations_raw_item_id"), "observations", ["raw_item_id"], unique=False
    )
    op.create_index(op.f("ix_observations_source_id"), "observations", ["source_id"], unique=False)


def downgrade():
    op.drop_index(op.f("ix_observations_source_id"), table_name="observations")
    op.drop_index(op.f("ix_observations_raw_item_id"), table_name="observations")
    op.drop_index(op.f("ix_observations_observed_at"), table_name="observations")
    op.drop_index(op.f("ix_observations_observation_type"), table_name="observations")
    op.drop_table("observations")
    op.drop_index(op.f("ix_raw_items_source_query_id"), table_name="raw_items")
    op.drop_index(op.f("ix_raw_items_source_id"), table_name="raw_items")
    op.drop_index(op.f("ix_raw_items_processing_status"), table_name="raw_items")
    op.drop_table("raw_items")
    op.drop_index(op.f("ix_source_queries_source_id"), table_name="source_queries")
    op.drop_table("source_queries")
    op.drop_table("sources")
