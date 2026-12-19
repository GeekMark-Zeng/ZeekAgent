"""Durable preview bytes and their frozen applicability boundary."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

compression_previews = Table(
    "zeek_compression_previews",
    metadata,
    Column("id", String, primary_key=True),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("artifact_id", String, ForeignKey("zeek_artifacts.id"), nullable=False),
    Column("capture_json", JSON, nullable=False),
    Column("preview_json", JSON, nullable=False),
    Column("applied_json", JSON),
)
