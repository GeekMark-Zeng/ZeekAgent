"""Persist independent settings versions without moving configuration ownership out of files."""

import sqlalchemy as sa
from alembic import op

revision = "0030_settings_views"
down_revision = "0029_workflow_debug"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_settings_views",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column("scope_id", sa.String()),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
