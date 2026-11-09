"""Questions asked about an opportunity, the searches run for each, and what they found."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c9d0e1f20007"
down_revision = "b8c9d0e10006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "research_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid()),
        sa.Column("question_type", sa.String(30), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("queries", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("finding", sa.Text(), server_default="", nullable=False),
        sa.Column("confidence", sa.String(10)),
        sa.Column("sources", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("prompt_version", sa.String(80), nullable=False),
        sa.Column("llm_call_id", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'answered', 'inconclusive', 'failed')",
            name="ck_research_questions_status_values",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_research_questions_confidence_values",
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["opportunities.id"],
            name="fk_research_questions_opportunity_id_opportunities",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_research_questions"),
    )
    op.create_index(
        "ix_research_questions_opportunity_id", "research_questions", ["opportunity_id"]
    )


def downgrade():
    op.drop_index("ix_research_questions_opportunity_id", "research_questions")
    op.drop_table("research_questions")
