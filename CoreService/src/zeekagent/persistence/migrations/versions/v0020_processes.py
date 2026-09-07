"""Persist managed process identities and output references."""

import sqlalchemy as sa
from alembic import op

revision = "0020_processes"
down_revision = "0019_run_continuations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_processes",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id")),
        sa.Column(
            "operation_id",
            sa.String(),
            sa.ForeignKey("zeek_operations.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
