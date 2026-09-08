"""Persist single-use OAuth transaction metadata without authorization codes or verifiers."""

import sqlalchemy as sa
from alembic import op

revision = "0027_authorizations"
down_revision = "0026_oauth_credentials"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_oauth_credentials", sa.Column("metadata_json", sa.JSON()))
    op.create_table(
        "zeek_authorizations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column(
            "server_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), nullable=False
        ),
        sa.Column("callback_alias", sa.String(), nullable=False),
        sa.Column("state_digest", sa.String()),
        sa.Column("callback_used", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_zeek_authorizations_callback_alias", "zeek_authorizations", ["callback_alias"]
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
