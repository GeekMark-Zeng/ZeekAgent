"""Track archived workspaces, deleted records and session purge jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0034_resource_lifecycle"
down_revision = "0033_installations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table(
        "zeek_workspaces", naming_convention={"uq": "uq_%(table_name)s_%(column_0_name)s"}
    ) as batch:
        batch.add_column(sa.Column("archived_at", sa.String()))
        batch.add_column(sa.Column("deleted_at", sa.String()))
        batch.drop_constraint("uq_zeek_workspaces_canonical_root", type_="unique")
    op.create_index(
        "uq_zeek_workspace_active_root",
        "zeek_workspaces",
        ["canonical_root"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
    )
    for name in ("deleted_at", "purged_at", "deletion_job_id"):
        op.add_column("zeek_sessions", sa.Column(name, sa.String()))


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
