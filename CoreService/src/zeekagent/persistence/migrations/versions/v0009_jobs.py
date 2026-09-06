"""Persist background jobs independently of client and agent-run lifetimes."""

import sqlalchemy as sa
from alembic import op

revision = "0009_jobs"
down_revision = "0008_providers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_jobs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False, unique=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id")),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("worker_token", sa.String()),
        sa.Column("recovery_policy", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
