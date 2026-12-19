"""Review resources and exclusive original-directory apply ownership."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

changesets = Table(
    "zeek_changesets",
    metadata,
    *resource_columns(),
    Column("working_copy_id", String, ForeignKey("zeek_working_copies.id"), nullable=False),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)

change_files = Table(
    "zeek_changeset_files",
    metadata,
    Column("changeset_id", String, ForeignKey("zeek_changesets.id"), primary_key=True),
    Column("file_id", String, primary_key=True),
    Column("ordinal", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)

workspace_job_owners = Table(
    "zeek_workspace_job_owners",
    metadata,
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), primary_key=True),
    Column("job_id", String, ForeignKey("zeek_jobs.id"), nullable=False, unique=True),
)
