"""Application-owned task records and actionable coordinator events."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import metadata

agent_tasks = Table(
    "zeek_agent_tasks",
    metadata,
    Column("id", String, primary_key=True),
    Column("development_id", String, nullable=False, index=True),
    Column("run_id", String, ForeignKey(runs.c.id), nullable=False),
    Column("logical_key", String, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("development_id", "run_id", "logical_key"),
)

# The indexed run_id is the original admission key. A task resumed in a later run
# keeps that idempotency key while its sealed snapshot follows the executing run.
executing_run_id = agent_tasks.c.snapshot_json["run_id"].as_string()

agent_task_events = Table(
    "zeek_agent_task_events",
    metadata,
    Column("sequence", Integer, primary_key=True, autoincrement=True),
    Column("development_id", String, nullable=False, index=True),
    Column("task_id", String, ForeignKey(agent_tasks.c.id), nullable=False),
    Column("payload_json", JSON, nullable=False),
    sqlite_autoincrement=True,
)
