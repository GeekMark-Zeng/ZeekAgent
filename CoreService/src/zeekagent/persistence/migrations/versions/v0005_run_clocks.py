"""Persist monotonic clock anchors scoped to their owning service instance."""

import sqlalchemy as sa
from alembic import op

revision = "0005_run_clocks"
down_revision = "0004_credentials"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_runs", sa.Column("clock_epoch", sa.String()))
    op.add_column("zeek_runs", sa.Column("clock_last_ns", sa.BigInteger()))


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
