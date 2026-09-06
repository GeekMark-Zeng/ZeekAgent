"""Persist the observed input sources for each model attempt."""

import sqlalchemy as sa
from alembic import op

revision = "0016_contexts"
down_revision = "0015_share_previews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_contexts",
        sa.Column("ordinal", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("id", sa.String(), unique=True, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column(
            "invocation_id", sa.String(), sa.ForeignKey("zeek_invocations.id"), nullable=False
        ),
        sa.Column(
            "attempt_id",
            sa.String(),
            sa.ForeignKey("zeek_attempts.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("context_epoch", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_zeek_context_session", "zeek_contexts", ["session_id", "context_epoch", "ordinal"]
    )
    op.create_index("ix_zeek_context_invocation", "zeek_contexts", ["invocation_id", "ordinal"])


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
