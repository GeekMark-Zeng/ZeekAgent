"""Persist session-owned MCP connections and versioned tool catalogs."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0025_mcp_connections"
down_revision = "0024_context_pins"
branch_labels = None
depends_on = None


def columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "zeek_mcp_connections",
        *columns(),
        sa.Column(
            "server_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), nullable=False
        ),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("job_id", sa.String(), sa.ForeignKey("zeek_jobs.id")),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("server_digest", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("server_id", "session_id", name="uq_zeek_mcp_session_server"),
    )
    op.create_table(
        "zeek_mcp_tools",
        *columns(),
        sa.Column(
            "server_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), nullable=False
        ),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("catalog_digest", sa.String(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("server_id", "name", name="uq_zeek_mcp_tool_name"),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
