"""One crowded-and-doable check per opportunity, and the status for ideas it screens out."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d0e1f2a30008"
down_revision = "c9d0e1f20007"
branch_labels = None
depends_on = None

OLD = (
    "status IN ('candidate', 'researching', 'promising', 'validating', 'build', "
    "'rejected', 'parked')"
)
NEW = (
    "status IN ('candidate', 'researching', 'promising', 'validating', 'build', "
    "'rejected', 'parked', 'screened_out')"
)


def upgrade():
    op.drop_constraint("ck_opportunities_status_values", "opportunities", type_="check")
    op.create_check_constraint("ck_opportunities_status_values", "opportunities", NEW)
    op.create_table(
        "opportunity_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid()),
        sa.Column("prompt_version", sa.String(80), nullable=False),
        sa.Column("llm_call_id", sa.Uuid()),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("crowded_verdict", sa.String(10), nullable=False),
        sa.Column("crowded_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("doable_verdict", sa.String(10), nullable=False),
        sa.Column("doable_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("competitors", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("list_articles", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("blockers", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("overridden_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "outcome IN ('passed', 'screened_out', 'unchecked')",
            name="ck_opportunity_checks_outcome_values",
        ),
        sa.CheckConstraint(
            "crowded_verdict IN ('pass', 'fail', 'unsure')",
            name="ck_opportunity_checks_crowded_values",
        ),
        sa.CheckConstraint(
            "doable_verdict IN ('pass', 'fail', 'unsure')",
            name="ck_opportunity_checks_doable_values",
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["opportunities.id"],
            name="fk_opportunity_checks_opportunity_id_opportunities",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_opportunity_checks"),
        sa.UniqueConstraint("opportunity_id", name="uq_opportunity_checks_opportunity_id"),
    )


def downgrade():
    op.drop_table("opportunity_checks")
    op.execute("UPDATE opportunities SET status = 'candidate' WHERE status = 'screened_out'")
    op.drop_constraint("ck_opportunities_status_values", "opportunities", type_="check")
    op.create_check_constraint("ck_opportunities_status_values", "opportunities", OLD)
