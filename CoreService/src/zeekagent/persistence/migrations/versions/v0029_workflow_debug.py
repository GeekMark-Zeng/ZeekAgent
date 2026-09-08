"""Persist workflow breakpoints independently of immutable run configuration."""

import sqlalchemy as sa
from alembic import op

revision = "0029_workflow_debug"
down_revision = "0028_workflow_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_workflow_debug",
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_workflow_edits",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("run_id", "key", name="uq_zeek_workflow_edit_key"),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
