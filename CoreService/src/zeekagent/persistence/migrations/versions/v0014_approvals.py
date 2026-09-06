"""Persist review requests, decisions, and reusable exact grants."""

import sqlalchemy as sa
from alembic import op

revision = "0014_approvals"
down_revision = "0013_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_approvals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("operation_id", sa.String(), sa.ForeignKey("zeek_operations.id"), nullable=False),
        sa.Column("request_version", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id")),
        sa.Column("job_id", sa.String(), sa.ForeignKey("zeek_jobs.id")),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("decision_json", sa.JSON()),
        sa.UniqueConstraint("operation_id", "request_version", name="uq_zeek_approval_request"),
    )
    op.create_table(
        "zeek_grants",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("scope_id", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("source_grant_id", sa.String(), sa.ForeignKey("zeek_grants.id")),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
