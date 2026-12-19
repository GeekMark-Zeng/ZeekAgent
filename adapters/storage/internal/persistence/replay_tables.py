"""Frozen replay input and effect previews; graph serialization stays framework-owned."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

replay_previews = Table(
    "zeek_replay_previews",
    metadata,
    Column("id", String, primary_key=True),
    Column("source_run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("expires_at", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    Column("payload_json", JSON, nullable=False),
)
