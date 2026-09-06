"""Persist immutable artifact metadata."""

import sqlalchemy as sa
from alembic import op

revision = "0011_artifacts"
down_revision = "0010_discoveries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_artifacts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
