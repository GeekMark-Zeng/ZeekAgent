"""Cache model discovery results independently of declared capabilities."""

import sqlalchemy as sa
from alembic import op

revision = "0010_discoveries"
down_revision = "0009_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_model_discoveries",
        sa.Column("provider_id", sa.String(), sa.ForeignKey("zeek_providers.id"), primary_key=True),
        sa.Column("target_digest", sa.String(), nullable=False),
        sa.Column("job_ordinal", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
