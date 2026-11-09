"""Every verdict the user gives an opportunity, with the reason, kept as history."""

import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e10006"
down_revision = "a7b8c9d00005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "opportunity_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "verdict IN ('interesting', 'not_interesting', 'park')",
            name="ck_opportunity_feedback_verdict_values",
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["opportunities.id"],
            name="fk_opportunity_feedback_opportunity_id_opportunities",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_opportunity_feedback"),
    )
    op.create_index(
        "ix_opportunity_feedback_opportunity_id", "opportunity_feedback", ["opportunity_id"]
    )


def downgrade():
    op.drop_index("ix_opportunity_feedback_opportunity_id", "opportunity_feedback")
    op.drop_table("opportunity_feedback")
