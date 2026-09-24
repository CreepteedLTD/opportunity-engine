"""Tie each observation to the prompt version and model call that produced it."""

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b80003"
down_revision = "d4e5f6a70002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("observations", sa.Column("prompt_version", sa.String(80)))
    op.add_column("observations", sa.Column("llm_call_id", sa.Uuid()))
    op.add_column(
        "observations", sa.Column("ordinal", sa.Integer(), server_default="0", nullable=False)
    )
    op.create_unique_constraint(
        "uq_observations_raw_item_id",
        "observations",
        ["raw_item_id", "prompt_version", "ordinal"],
    )


def downgrade():
    op.drop_constraint("uq_observations_raw_item_id", "observations", type_="unique")
    op.drop_column("observations", "ordinal")
    op.drop_column("observations", "llm_call_id")
    op.drop_column("observations", "prompt_version")
