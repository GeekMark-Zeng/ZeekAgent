"""Add independently versioned context pins and retain selections by epoch."""

import sqlalchemy as sa
from alembic import op

revision = "0024_context_pins"
down_revision = "0023_replays"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "zeek_sessions",
        sa.Column("context_revision", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        sa.text(
            "UPDATE zeek_sessions SET context_revision = COALESCE((SELECT MAX(version) "
            "FROM zeek_contexts WHERE zeek_contexts.session_id = zeek_sessions.id), 0)"
        )
    )
    op.add_column(
        "zeek_sessions", sa.Column("pin_version", sa.Integer(), nullable=False, server_default="1")
    )
    op.create_table(
        "zeek_context_pin_sets",
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), primary_key=True),
        sa.Column("context_epoch", sa.Integer(), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
