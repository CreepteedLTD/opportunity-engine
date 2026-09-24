"""Store every web search: query, results, cost."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f6a7b8c90004"
down_revision = "e5f6a7b80003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "web_searches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid()),
        sa.Column("step_key", sa.String(200), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("purpose", sa.String(50), nullable=False),
        sa.Column("results", postgresql.JSONB(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6), server_default="0", nullable=False),
        sa.Column("latency_ms", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('succeeded', 'failed')", name="ck_web_searches_status_values"
        ),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], name="fk_web_searches_run_id_runs"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], name="fk_web_searches_task_id_tasks"),
        sa.PrimaryKeyConstraint("id", name="pk_web_searches"),
        sa.UniqueConstraint("step_key", name="uq_web_searches_step_key"),
    )
    op.create_index("ix_web_searches_run_id", "web_searches", ["run_id"])
    op.create_index("ix_web_searches_task_id", "web_searches", ["task_id"])
    op.create_index("ix_web_searches_status", "web_searches", ["status"])


def downgrade():
    op.drop_table("web_searches")
