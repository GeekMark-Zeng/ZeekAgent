"""Persist historical replay previews and immutable input provenance."""

import sqlalchemy as sa
from alembic import op

revision = "0023_replays"
down_revision = "0022_forks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_replay_previews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("source_run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column("expires_at", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
