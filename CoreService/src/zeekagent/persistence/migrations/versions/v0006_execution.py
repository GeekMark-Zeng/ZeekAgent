"""Persist invocations, individual attempts, usage facts, and stream projection identities."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0006_execution"
down_revision = "0005_run_clocks"
branch_labels = None
depends_on = None


def resource_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "zeek_invocations",
        *resource_columns(),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column("parent_id", sa.String(), sa.ForeignKey("zeek_invocations.id")),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("execution_key", sa.String(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("run_id", "execution_key", name="uq_zeek_invocation_execution"),
        sa.UniqueConstraint("run_id", "ordinal", name="uq_zeek_invocation_ordinal"),
    )
    op.create_index("ix_zeek_invocations_run", "zeek_invocations", ["run_id", "created_at"])
    op.create_table(
        "zeek_attempts",
        *resource_columns(),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column(
            "invocation_id", sa.String(), sa.ForeignKey("zeek_invocations.id"), nullable=False
        ),
        sa.Column("parent_attempt_id", sa.String(), sa.ForeignKey("zeek_attempts.id")),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("execution_key", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("run_id", "execution_key", name="uq_zeek_attempt_execution"),
        sa.UniqueConstraint("run_id", "ordinal", name="uq_zeek_attempt_ordinal"),
    )
    op.create_index("ix_zeek_attempts_run", "zeek_attempts", ["run_id", "created_at"])
    op.create_table(
        "zeek_usage_records",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "attempt_id",
            sa.String(),
            sa.ForeignKey("zeek_attempts.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column(
            "invocation_id", sa.String(), sa.ForeignKey("zeek_invocations.id"), nullable=False
        ),
        sa.Column("model_ref", sa.String()),
        sa.Column("usage_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_message_streams",
        sa.Column("attempt_id", sa.String(), sa.ForeignKey("zeek_attempts.id"), primary_key=True),
        sa.Column(
            "message_id",
            sa.String(),
            sa.ForeignKey("zeek_messages.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("blocks_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_stream_fragments",
        sa.Column("attempt_id", sa.String(), sa.ForeignKey("zeek_attempts.id"), primary_key=True),
        sa.Column("event_key", sa.String(), primary_key=True),
        sa.Column("digest", sa.String(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
