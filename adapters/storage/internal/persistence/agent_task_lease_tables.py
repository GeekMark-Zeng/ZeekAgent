"""Persistent child worker leases with monotonic execution fencing."""

from sqlalchemy import Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.tables import metadata

agent_task_leases = Table(
    "zeek_agent_task_leases",
    metadata,
    Column("task_id", String, ForeignKey(agent_tasks.c.id), primary_key=True),
    Column("owner", String, nullable=True),
    Column("token", Integer, nullable=False),
    Column("expires_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
)
