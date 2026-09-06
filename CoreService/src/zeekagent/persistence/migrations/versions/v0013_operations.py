"""Persist stable operation state and preserve reconciliation evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0013_operations"
down_revision = "0012_memories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_operations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("owner_key", sa.String(), nullable=False),
        sa.Column("logical_key", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id")),
        sa.Column("job_id", sa.String(), sa.ForeignKey("zeek_jobs.id")),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("claim_token", sa.String()),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("owner_key", "logical_key", name="uq_zeek_operation_identity"),
    )
    op.create_table(
        "zeek_operation_resolutions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("operation_id", sa.String(), sa.ForeignKey("zeek_operations.id"), nullable=False),
        sa.Column("request_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_retention_pins",
        sa.Column("target_kind", sa.String(), primary_key=True),
        sa.Column("target_id", sa.String(), primary_key=True),
        sa.Column("owner_kind", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), primary_key=True),
        sa.Column("reason", sa.String(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
