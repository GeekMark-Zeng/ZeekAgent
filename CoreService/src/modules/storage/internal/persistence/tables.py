"""Application-owned tables; framework tables are intentionally absent."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, MetaData, String, Table

metadata = MetaData()

service_meta = Table(
    "zeek_service_meta",
    metadata,
    Column("key", String, primary_key=True),
    Column("value_json", JSON, nullable=False),
    Column("version", Integer, nullable=False, server_default="1"),
)

events = Table(
    "zeek_events",
    metadata,
    Column("sequence", Integer, primary_key=True, autoincrement=True),
    Column("event_id", String, unique=True, nullable=False),
    Column("epoch", String, nullable=False),
    Column("session_id", String, index=True),
    Column("turn_id", String),
    Column("run_id", String, index=True),
    Column("job_id", String),
    Column("generation", Integer),
    Column("invocation_id", String),
    Column("attempt_id", String),
    Column("type", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("committed_at", String, nullable=False),
    sqlite_autoincrement=True,
)

idempotency = Table(
    "zeek_idempotency",
    metadata,
    Column("method", String, primary_key=True),
    Column("normalized_path", String, primary_key=True),
    Column("key", String, primary_key=True),
    Column("request_hash", String, nullable=False),
    Column("response_json", JSON, nullable=False),
    Column("created_at", String, nullable=False),
)

list_snapshots = Table(
    "zeek_list_snapshots",
    metadata,
    Column("id", String, primary_key=True),
    Column("query_digest", String, nullable=False),
    Column("page_size", Integer, nullable=False),
    Column("expires_at", String, nullable=False),
)

list_snapshot_items = Table(
    "zeek_list_snapshot_items",
    metadata,
    Column("snapshot_id", String, ForeignKey("zeek_list_snapshots.id"), primary_key=True),
    Column("ordinal", Integer, primary_key=True),
    Column("payload_json", JSON, nullable=False),
)

page_cursors = Table(
    "zeek_page_cursors",
    metadata,
    Column("token", String, primary_key=True),
    Column("snapshot_id", String, ForeignKey("zeek_list_snapshots.id"), nullable=False),
    Column("offset", Integer, nullable=False),
)
