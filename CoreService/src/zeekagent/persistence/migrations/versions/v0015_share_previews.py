"""Persist exact preview bytes and unique publication ownership."""

import sqlalchemy as sa
from alembic import op

revision = "0015_share_previews"
down_revision = "0014_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_share_previews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("workspace_id", sa.String()),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("job_id", sa.String(), sa.ForeignKey("zeek_jobs.id")),
        sa.Column("publish_request_json", sa.JSON()),
        sa.Column("accepted_json", sa.JSON()),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
