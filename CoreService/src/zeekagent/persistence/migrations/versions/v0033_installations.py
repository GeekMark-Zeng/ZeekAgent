"""Persist reviewed installation plans and composite resource ownership."""

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0033_installations"
down_revision = "0032_compression_previews"
branch_labels = None
depends_on = None


def columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "zeek_installation_plans",
        *columns(),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("target_name", sa.String(), nullable=False),
        sa.Column("target_root", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), sa.ForeignKey("zeek_jobs.id")),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_plugin_installations",
        *columns(),
        sa.Column("scope_key", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id")),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("root", sa.String(), nullable=False),
        sa.Column("environment_id", sa.String()),
        sa.Column(
            "plan_id", sa.String(), sa.ForeignKey("zeek_installation_plans.id"), nullable=False
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_index(
        "uq_zeek_plugin_name",
        "zeek_plugin_installations",
        ["scope_key", "name"],
        unique=True,
        sqlite_where=sa.text("deleted = 0"),
    )
    op.create_table(
        "zeek_plugin_components",
        sa.Column(
            "plugin_id",
            sa.String(),
            sa.ForeignKey("zeek_plugin_installations.id"),
            primary_key=True,
        ),
        sa.Column(
            "resource_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), primary_key=True
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
