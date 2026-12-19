"""Managed copy identities and immutable captured baselines."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

working_copies = Table(
    "zeek_working_copies",
    metadata,
    *resource_columns(),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False, unique=True),
    Column("job_id", String, ForeignKey("zeek_jobs.id"), nullable=False, unique=True),
    Column("status", String, nullable=False),
    Column("capture_job_id", String),
    Column("snapshot_json", JSON, nullable=False),
)

file_snapshots = Table(
    "zeek_snapshots",
    metadata,
    Column("id", String, primary_key=True),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("created_at", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
