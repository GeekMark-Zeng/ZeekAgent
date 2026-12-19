"""Message-version file boundaries, execution fences, and frozen fork previews."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

copy_snapshot_cursors = Table(
    "zeek_copy_snapshot_cursors",
    metadata,
    Column("working_copy_id", String, ForeignKey("zeek_working_copies.id"), primary_key=True),
    Column("effect_epoch", Integer, nullable=False, server_default="0"),
    Column("snapshot_epoch", Integer),
    Column("snapshot_id", String, ForeignKey("zeek_snapshots.id")),
)

fork_anchors = Table(
    "zeek_fork_anchors",
    metadata,
    Column("id", String, primary_key=True),
    Column("source_session_id", String, ForeignKey("zeek_sessions.id"), nullable=False, index=True),
    Column("message_id", String, ForeignKey("zeek_messages.id")),
    Column("message_ordinal", Integer, nullable=False),
    Column("message_version", Integer),
    Column("snapshot_id", String, ForeignKey("zeek_snapshots.id"), nullable=False),
    Column("exact", Boolean, nullable=False),
    Column("created_at", String, nullable=False),
)

fork_previews = Table(
    "zeek_fork_previews",
    metadata,
    Column("id", String, primary_key=True),
    Column("source_session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("expires_at", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    Column("payload_json", JSON, nullable=False),
)
