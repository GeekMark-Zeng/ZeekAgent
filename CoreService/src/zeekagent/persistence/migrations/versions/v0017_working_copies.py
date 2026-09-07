"""Persist copy preparation jobs and captured content baselines."""

import sqlalchemy as sa
from alembic import op

revision = "0017_working_copies"
down_revision = "0016_contexts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_working_copies",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id"), nullable=False),
        sa.Column(
            "session_id",
            sa.String(),
            sa.ForeignKey("zeek_sessions.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "job_id", sa.String(), sa.ForeignKey("zeek_jobs.id"), nullable=False, unique=True
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id"), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
