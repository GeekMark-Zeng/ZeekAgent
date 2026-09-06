"""Add encrypted credentials and environment references."""

import sqlalchemy as sa
from alembic import op

revision = "0004_credentials"
down_revision = "0003_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_credentials",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("scope", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id")),
        sa.Column("env_var", sa.String()),
        sa.Column("key_id", sa.String()),
        sa.Column("format_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("ciphertext", sa.LargeBinary()),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("revoked_at", sa.String()),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
