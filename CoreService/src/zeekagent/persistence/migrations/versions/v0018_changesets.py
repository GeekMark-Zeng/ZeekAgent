"""Persist review proposals, capture reservations and apply ownership."""

import sqlalchemy as sa
from alembic import op

revision = "0018_changesets"
down_revision = "0017_working_copies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_working_copies", sa.Column("capture_job_id", sa.String(), nullable=True))
    op.create_table(
        "zeek_changesets",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.Column(
            "working_copy_id", sa.String(), sa.ForeignKey("zeek_working_copies.id"), nullable=False
        ),
        sa.Column("workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id"), nullable=False),
        sa.Column("session_id", sa.String(), sa.ForeignKey("zeek_sessions.id"), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_changeset_files",
        sa.Column(
            "changeset_id", sa.String(), sa.ForeignKey("zeek_changesets.id"), primary_key=True
        ),
        sa.Column("file_id", sa.String(), primary_key=True),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_apply_owners",
        sa.Column(
            "workspace_id", sa.String(), sa.ForeignKey("zeek_workspaces.id"), primary_key=True
        ),
        sa.Column(
            "job_id", sa.String(), sa.ForeignKey("zeek_jobs.id"), nullable=False, unique=True
        ),
    )


def downgrade() -> None:
    raise RuntimeError("Use a verified backup to restore an older service version.")
