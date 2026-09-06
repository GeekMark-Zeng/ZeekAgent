"""Index file-backed provider resources and persist explicit target activations."""

import sqlalchemy as sa
from alembic import op

revision = "0008_providers"
down_revision = "0007_configuration_mutations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_providers",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("root", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id")),
        sa.Column("source_key", sa.String(), nullable=False),
        sa.Column("entry_json", sa.JSON(), nullable=False),
        sa.Column("activation_digest", sa.String()),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_provider_versions",
        sa.Column("provider_id", sa.String(), sa.ForeignKey("zeek_providers.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
