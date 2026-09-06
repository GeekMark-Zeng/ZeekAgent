"""Journal atomic source-file updates before publishing their business projections."""

import sqlalchemy as sa
from alembic import op

revision = "0007_configuration_mutations"
down_revision = "0006_execution"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_configuration_mutations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("pending_path", sa.String(), unique=True),
        sa.Column("root", sa.String(), nullable=False),
        sa.Column("workspace", sa.Boolean(), nullable=False),
        sa.Column("base_digest", sa.String(), nullable=False),
        sa.Column("target_digest", sa.String(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON()),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
