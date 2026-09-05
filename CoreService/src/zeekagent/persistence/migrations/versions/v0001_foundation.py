"""Create metadata, committed events, idempotency, and list snapshots."""

import sqlalchemy as sa
from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "zeek_service_meta",
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("value_json", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_table(
        "zeek_events",
        sa.Column("sequence", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String(), unique=True, nullable=False),
        sa.Column("epoch", sa.String(), nullable=False),
        sa.Column("session_id", sa.String()),
        sa.Column("turn_id", sa.String()),
        sa.Column("run_id", sa.String()),
        sa.Column("job_id", sa.String()),
        sa.Column("generation", sa.Integer()),
        sa.Column("invocation_id", sa.String()),
        sa.Column("attempt_id", sa.String()),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("committed_at", sa.String(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_zeek_events_session_id", "zeek_events", ["session_id"])
    op.create_index("ix_zeek_events_run_id", "zeek_events", ["run_id"])
    op.create_table(
        "zeek_idempotency",
        sa.Column("method", sa.String(), primary_key=True),
        sa.Column("normalized_path", sa.String(), primary_key=True),
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("request_hash", sa.String(), nullable=False),
        sa.Column("response_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_table(
        "zeek_list_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("query_digest", sa.String(), nullable=False),
        sa.Column("page_size", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.String(), nullable=False),
    )
    op.create_table(
        "zeek_list_snapshot_items",
        sa.Column(
            "snapshot_id", sa.String(), sa.ForeignKey("zeek_list_snapshots.id"), primary_key=True
        ),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("payload_json", sa.JSON(), nullable=False),
    )
    op.create_table(
        "zeek_page_cursors",
        sa.Column("token", sa.String(), primary_key=True),
        sa.Column(
            "snapshot_id", sa.String(), sa.ForeignKey("zeek_list_snapshots.id"), nullable=False
        ),
        sa.Column("offset", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    raise RuntimeError("Automatic schema downgrade is unsupported; restore a verified backup.")
