"""Durable task messages whose delivery follows the child graph checkpoint."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.tables import metadata

agent_task_messages = Table(
    "zeek_agent_task_messages",
    metadata,
    Column("sequence", Integer, primary_key=True, autoincrement=True),
    Column("id", String, nullable=False, unique=True),
    Column("task_id", String, ForeignKey(agent_tasks.c.id), nullable=False, index=True),
    Column("logical_key", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    UniqueConstraint("task_id", "logical_key"),
    sqlite_autoincrement=True,
)

agent_task_message_receipts = Table(
    "zeek_agent_task_message_receipts",
    metadata,
    Column("task_id", String, ForeignKey(agent_tasks.c.id), primary_key=True),
    Column("cursor", Integer, nullable=False),
)
