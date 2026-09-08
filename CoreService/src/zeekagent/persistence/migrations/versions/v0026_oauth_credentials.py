"""Bind native OAuth registration and token credentials to exact MCP configurations."""

import sqlalchemy as sa
from alembic import op

revision = "0026_oauth_credentials"
down_revision = "0025_mcp_connections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_oauth_credentials",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "server_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), nullable=False
        ),
        sa.Column("config_digest", sa.String(), nullable=False),
        sa.Column("client_credential_id", sa.String(), sa.ForeignKey("zeek_credentials.id")),
        sa.Column("token_credential_id", sa.String(), sa.ForeignKey("zeek_credentials.id")),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
