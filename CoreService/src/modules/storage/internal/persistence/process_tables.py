"""Processes are durable identities; operating-system PIDs are never public control tokens."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table

from zeekagent.modules.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.modules.storage.internal.persistence.tables import metadata

processes = Table(
    "zeek_processes",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id")),
    Column("operation_id", String, ForeignKey("zeek_operations.id"), nullable=False, unique=True),
    Column("status", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
