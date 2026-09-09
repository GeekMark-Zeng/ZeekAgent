"""Index exact summary artifacts for source-validated reuse in later executions."""

import sqlalchemy as sa
from alembic import op

revision = "0031_context_summaries"
down_revision = "0030_settings_views"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_context_summaries",
        sa.Column("artifact_id", sa.String(), sa.ForeignKey("zeek_artifacts.id"), primary_key=True),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("context_epoch", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_zeek_context_summary_scope", "zeek_context_summaries", ["session_id", "context_epoch"]
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
