"""Persist explicit compression previews and their application result."""

import sqlalchemy as sa
from alembic import op

revision = "0032_compression_previews"
down_revision = "0031_context_summaries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_compression_previews",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("artifact_id", sa.String(), sa.ForeignKey("zeek_artifacts.id"), nullable=False),
        sa.Column("capture_json", sa.JSON(), nullable=False),
        sa.Column("preview_json", sa.JSON(), nullable=False),
        sa.Column("applied_json", sa.JSON()),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
