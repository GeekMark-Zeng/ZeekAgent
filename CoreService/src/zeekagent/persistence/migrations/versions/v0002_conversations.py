"""Add workspaces, conversations, immutable history, and its search projection."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0002_conversations"
down_revision = "0001_foundation"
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
    op.create_table(
        "zeek_workspaces",
        *_resource_columns(),
        sa.Column("canonical_root", sa.String(), nullable=False, unique=True),
        sa.Column("display_name", sa.String(), nullable=False),
        sa.Column("vcs_kind", sa.String(), nullable=False),
        sa.Column("root_identity", sa.JSON(), nullable=False),
        sa.Column("configuration_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "zeek_sessions",
        *_resource_columns(),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id")),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("default_agent", sa.String(), nullable=False),
        sa.Column("model_ref", sa.String()),
        sa.Column("execution_mode", sa.String(), nullable=False),
        sa.Column("parent_session_id", sa.String(), sa.ForeignKey("zeek_sessions.id")),
        sa.Column("working_copy_id", sa.String()),
        sa.Column("archived_at", sa.String()),
        sa.Column("context_epoch", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "zeek_turns",
        *_resource_columns(),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("input_json", sa.JSON(), nullable=False),
        sa.Column("effective_run_id", sa.String()),
        sa.UniqueConstraint("session_id", "ordinal", name="uq_zeek_turn_ordinal"),
    )
    op.create_table(
        "zeek_messages",
        *_resource_columns(),
        sa.Column(
            "owner_session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False
        ),
        sa.Column("turn_id", sa.String(), sa.ForeignKey("zeek_turns.id")),
        sa.Column("invocation_id", sa.String()),
        sa.Column("attempt_id", sa.String()),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("agent_name", sa.String()),
        sa.Column("content_json", sa.JSON(), nullable=False),
        sa.Column("content_digest", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("source_ids", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_session_messages",
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), primary_key=True),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("message_id", sa.String(), sa.ForeignKey("zeek_messages.id"), nullable=False),
        sa.Column("inherited_from", sa.String(), sa.ForeignKey("zeek_sessions.id")),
        sa.Column("frozen_version", sa.Integer()),
        sa.Column("pinned", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("context_epoch", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "zeek_message_versions",
        sa.Column("message_id", sa.String(), sa.ForeignKey("zeek_messages.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.execute(
        "CREATE VIRTUAL TABLE zeek_message_search USING fts5("
        "message_id UNINDEXED, version UNINDEXED, tokens, display_text UNINDEXED, "
        "tokenize='unicode61 remove_diacritics 2')"
    )


def downgrade() -> None:
    raise RuntimeError("Automatic schema downgrade is unsupported; restore a verified backup.")
