"""Preserve bounded attention surface history separately from deduplicated items."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "94bf12a7c001"
down_revision = "7a43ea533227"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "source_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("surface", sa.String(80), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_source_snapshots"),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name="fk_source_snapshots_source_id_sources"
        ),
    )
    op.create_index("ix_source_snapshots_source_id", "source_snapshots", ["source_id"])
    op.create_index("ix_source_snapshots_captured_at", "source_snapshots", ["captured_at"])


def downgrade():
    op.drop_table("source_snapshots")
