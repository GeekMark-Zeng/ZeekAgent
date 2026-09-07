"""Add versioned file resources and extend the existing configuration write journal."""

import sqlalchemy as sa
from alembic import op

revision = "0021_resource_catalog"
down_revision = "0020_processes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_configuration_mutations", sa.Column("relative_path", sa.String()))
    op.add_column(
        "zeek_configuration_mutations",
        sa.Column("delete_target", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_table(
        "zeek_resource_catalog",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("root", sa.String()),
        sa.Column("relative_path", sa.String()),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id")),
        sa.Column("source_scope", sa.String(), nullable=False),
        sa.Column("source_key", sa.String(), nullable=False),
        sa.Column("entry_json", sa.JSON(), nullable=False),
        sa.Column("source_digest", sa.String(), nullable=False),
        sa.Column("enabled_override", sa.Boolean()),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_resource_versions",
        sa.Column(
            "resource_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), primary_key=True
        ),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
