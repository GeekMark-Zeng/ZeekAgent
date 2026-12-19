"""Processes are durable identities; operating-system PIDs are never public control tokens."""

from sqlalchemy import JSON, Column, ForeignKey, Index, String, Table, literal_column

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

processes = Table(
    "zeek_processes",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id")),
    Column("operation_id", String, ForeignKey("zeek_operations.id"), nullable=False, unique=True),
    Column("status", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)

# Keep the partial-index predicate identical in the schema and recovery queries.
live_process = processes.c.status.in_(
    (literal_column("'starting'"), literal_column("'running'"), literal_column("'stopping'"))
)
live_run_processes = Index(
    "ix_zeek_live_run_processes",
    processes.c.run_id,
    processes.c.operation_id,
    sqlite_where=live_process,
)
