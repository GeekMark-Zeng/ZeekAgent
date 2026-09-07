"""Persist native checkpoint continuations separately from new-turn queues."""

import sqlalchemy as sa
from alembic import op

revision = "0019_run_continuations"
down_revision = "0018_changesets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_run_continuations",
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), primary_key=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("active_origin_ms", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
