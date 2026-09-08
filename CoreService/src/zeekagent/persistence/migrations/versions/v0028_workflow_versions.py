"""Retain immutable executable workflow versions independently of mutable source catalogs."""

import sqlalchemy as sa
from alembic import op

revision = "0028_workflow_versions"
down_revision = "0027_authorizations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_workflow_versions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column(
            "workflow_id", sa.String(), sa.ForeignKey("zeek_resource_catalog.id"), nullable=False
        ),
        sa.Column("document_digest", sa.String(), nullable=False),
        sa.Column("compiled_graph_digest", sa.String(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("dependencies_json", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workflow_id", "version", name="uq_zeek_workflow_version_number"),
        sa.UniqueConstraint(
            "workflow_id", "compiled_graph_digest", name="uq_zeek_workflow_compilation"
        ),
    )
    op.create_table(
        "zeek_workflow_dependencies",
        sa.Column(
            "version_id", sa.String(), sa.ForeignKey("zeek_workflow_versions.id"), primary_key=True
        ),
        sa.Column("resource_kind", sa.String(), primary_key=True),
        sa.Column("resource_id", sa.String(), primary_key=True),
        sa.Column("digest", sa.String(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
