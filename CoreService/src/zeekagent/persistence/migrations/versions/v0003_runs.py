"""Add durable main-run scheduling, inputs, and fixed graph configuration."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0003_runs"
down_revision = "0002_conversations"
branch_labels = None
depends_on = None


def _resource_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("zeek_sessions", sa.Column("active_run_id", sa.String()))
    op.create_table(
        "zeek_config_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_table(
        "zeek_graph_threads",
        sa.Column("thread_id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("graph_version", sa.String(), nullable=False),
        sa.Column("config_digest", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
    )
    op.create_table(
        "zeek_runs",
        *_resource_columns(),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("turn_id", sa.String(), sa.ForeignKey("zeek_turns.id"), nullable=False),
        sa.Column(
            "thread_id", sa.String(), sa.ForeignKey("zeek_graph_threads.thread_id"), nullable=False
        ),
        sa.Column(
            "config_snapshot_id",
            sa.String(),
            sa.ForeignKey("zeek_config_snapshots.id"),
            nullable=False,
        ),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("slot_session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), unique=True),
        sa.Column("worker_owner", sa.String()),
        sa.Column("active_since", sa.String()),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "slot_session_id IS NULL OR slot_session_id = session_id", name="ck_zeek_run_slot_owner"
        ),
        sa.CheckConstraint(
            "status NOT IN ('queued','succeeded','failed','cancelled') OR slot_session_id IS NULL",
            name="ck_zeek_run_slot_state",
        ),
    )
    op.create_index("ix_zeek_runs_queue", "zeek_runs", ["status", "created_at"])
    op.create_index("ix_zeek_runs_turn", "zeek_runs", ["turn_id", "created_at"])
    op.create_table(
        "zeek_run_inputs",
        *_resource_columns(),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("expected_generation", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_index("ix_zeek_run_inputs_pending", "zeek_run_inputs", ["run_id", "status"])
    op.create_table(
        "zeek_run_questions",
        *_resource_columns(),
        sa.Column("run_id", sa.String(), sa.ForeignKey("zeek_runs.id"), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("prompt", sa.String(), nullable=False),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("input_id", sa.String(), sa.ForeignKey("zeek_run_inputs.id")),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
