"""Opportunities, the observations behind them, and which observations were considered."""

import sqlalchemy as sa
from alembic import op

revision = "a7b8c9d00005"
down_revision = "f6a7b8c90004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "opportunities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="candidate", nullable=False),
        sa.Column("opportunity_type", sa.String(40), nullable=False),
        sa.Column("target_user", sa.Text(), nullable=False),
        sa.Column("problem_or_behavior", sa.Text(), nullable=False),
        sa.Column("proposed_mechanism", sa.Text(), nullable=False),
        sa.Column("why_now", sa.Text(), nullable=False),
        sa.Column("distribution_hypothesis", sa.Text(), nullable=False),
        sa.Column("monetization_hypothesis", sa.Text(), nullable=False),
        sa.Column("time_to_test", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.String(80), nullable=False),
        sa.Column("llm_call_id", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('candidate', 'researching', 'promising', 'validating', 'build', "
            "'rejected', 'parked')",
            name="ck_opportunities_status_values",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_opportunities"),
    )
    op.create_index("ix_opportunities_status", "opportunities", ["status"])
    op.create_table(
        "opportunity_observations",
        sa.Column("opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("observation_id", sa.Uuid(), nullable=False),
        sa.Column("llm_call_id", sa.Uuid()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["opportunity_id"],
            ["opportunities.id"],
            name="fk_opportunity_observations_opportunity_id_opportunities",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["observation_id"],
            ["observations.id"],
            name="fk_opportunity_observations_observation_id_observations",
        ),
        sa.PrimaryKeyConstraint(
            "opportunity_id", "observation_id", name="pk_opportunity_observations"
        ),
    )
    op.create_index(
        "ix_opportunity_observations_observation_id",
        "opportunity_observations",
        ["observation_id"],
    )
    op.add_column("observations", sa.Column("considered_at", sa.DateTime(timezone=True)))
    op.create_index("ix_observations_considered_at", "observations", ["considered_at"])


def downgrade():
    op.drop_index("ix_observations_considered_at", "observations")
    op.drop_column("observations", "considered_at")
    op.drop_index("ix_opportunity_observations_observation_id", "opportunity_observations")
    op.drop_table("opportunity_observations")
    op.drop_index("ix_opportunities_status", "opportunities")
    op.drop_table("opportunities")
