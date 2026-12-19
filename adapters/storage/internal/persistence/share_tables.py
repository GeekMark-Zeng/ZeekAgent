"""Immutable preview content and its one accepted publication job."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

share_previews = Table(
    "zeek_share_previews",
    metadata,
    Column("id", String, primary_key=True),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("workspace_id", String),
    Column("snapshot_json", JSON, nullable=False),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("publish_request_json", JSON),
    Column("accepted_json", JSON),
)
