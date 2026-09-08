"""Add immutable fork previews and message-version file-boundary fences."""

import sqlalchemy as sa
from alembic import op

revision = "0022_forks"
down_revision = "0021_resource_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_copy_snapshot_cursors",
        sa.Column(
            "working_copy_id",
            sa.String(),
            sa.ForeignKey("zeek_working_copies.id"),
            primary_key=True,
        ),
        sa.Column("effect_epoch", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("snapshot_epoch", sa.Integer()),
        sa.Column("snapshot_id", sa.String(), sa.ForeignKey("zeek_snapshots.id")),
    )
    op.create_table(
        "zeek_fork_anchors",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "source_session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False
        ),
        sa.Column("message_id", sa.String(), sa.ForeignKey("zeek_messages.id")),
        sa.Column("message_ordinal", sa.Integer(), nullable=False),
        sa.Column("message_version", sa.Integer()),
        sa.Column("snapshot_id", sa.String(), sa.ForeignKey("zeek_snapshots.id"), nullable=False),
        sa.Column("exact", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index(
        "ix_zeek_fork_anchors_source_session_id", "zeek_fork_anchors", ["source_session_id"]
    )
    op.create_table(
        "zeek_fork_previews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "source_session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False
        ),
        sa.Column("expires_at", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
