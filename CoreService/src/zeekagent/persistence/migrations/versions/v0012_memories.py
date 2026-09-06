"""Add Store mutation intents, deletion suppression, and rebuildable keyword search."""

import sqlalchemy as sa
from alembic import op

revision = "0012_memories"
down_revision = "0011_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_memory_catalog",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("scope_id", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_table(
        "zeek_memory_mutations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("memory_id", sa.String(), nullable=False),
        sa.Column("namespace_json", sa.JSON(), nullable=False),
        sa.Column("mutation_kind", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON()),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("base_version", sa.Integer()),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.Column("request_json", sa.JSON(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("path", sa.String(), nullable=False),
        sa.Column("idempotency_key", sa.String()),
    )
    op.create_index(
        "uq_zeek_memory_pending",
        "zeek_memory_mutations",
        ["memory_id"],
        unique=True,
        sqlite_where=sa.text("status = 'prepared'"),
    )
    op.create_table(
        "zeek_memory_suppressions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("scope_id", sa.String(), nullable=False),
        sa.Column("source_digest", sa.String()),
        sa.Column("content_fingerprint", sa.String(), nullable=False),
    )
    op.execute(
        "CREATE VIRTUAL TABLE zeek_memory_search USING fts5("
        "memory_id UNINDEXED, tokens, tokenize='unicode61 remove_diacritics 2')"
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
