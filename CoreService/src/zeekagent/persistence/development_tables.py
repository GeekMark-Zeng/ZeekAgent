"""Task lifecycle, execution segments, and live file reservations."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.persistence.conversation_tables import sessions
from zeekagent.persistence.tables import metadata

developments = Table(
    "zeek_developments",
    metadata,
    Column("id", String, primary_key=True),
    Column("session_id", String, ForeignKey(sessions.c.id), nullable=False, index=True),
    Column("status", String, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)

development_executions = Table(
    "zeek_development_executions",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("development_id", String, ForeignKey(developments.c.id), nullable=False, index=True),
    Column("epoch", Integer, nullable=False),
    Column("mode", String, nullable=False),
    Column("status", String, nullable=False),
)

development_file_reservations = Table(
    "zeek_development_file_reservations",
    metadata,
    Column("root_key", String, primary_key=True),
    Column("path_key", String, primary_key=True),
    Column("development_id", String, nullable=False, index=True),
    Column("executor", String, nullable=False),
    Column("version", Integer, nullable=False),
)

development_file_executors = Table(
    "zeek_development_file_executors",
    metadata,
    Column("development_id", String, primary_key=True),
    Column("task_id", String, primary_key=True),
    Column("temporary_main", Integer, nullable=False, server_default="0"),
    Column("revision", Integer, nullable=False, server_default="1"),
)
