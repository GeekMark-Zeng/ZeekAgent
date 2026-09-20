"""Allow a conversation to override its selected model's reasoning effort."""

import sqlalchemy as sa
from alembic import op

revision = "0036_session_reasoning"
down_revision = "0035_session_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_sessions", sa.Column("reasoning_effort", sa.String()))


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
