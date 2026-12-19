"""Execution journals, usage facts, and idempotent stream projection markers."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

invocations = Table(
    "zeek_invocations",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("parent_id", String, ForeignKey("zeek_invocations.id")),
    Column("ordinal", Integer, nullable=False),
    Column("execution_key", String, nullable=False),
    Column("generation", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("run_id", "execution_key", name="uq_zeek_invocation_execution"),
    UniqueConstraint("run_id", "ordinal", name="uq_zeek_invocation_ordinal"),
)
Index("ix_zeek_invocations_run", invocations.c.run_id, invocations.c.created_at)
attempts = Table(
    "zeek_attempts",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("invocation_id", String, ForeignKey("zeek_invocations.id"), nullable=False),
    Column("parent_attempt_id", String, ForeignKey("zeek_attempts.id")),
    Column("ordinal", Integer, nullable=False),
    Column("execution_key", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("attempt_number", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("run_id", "execution_key", name="uq_zeek_attempt_execution"),
    UniqueConstraint("run_id", "ordinal", name="uq_zeek_attempt_ordinal"),
)
Index("ix_zeek_attempts_run", attempts.c.run_id, attempts.c.created_at)
usage_records = Table(
    "zeek_usage_records",
    metadata,
    Column("id", String, primary_key=True),
    Column("attempt_id", String, ForeignKey("zeek_attempts.id"), nullable=False, unique=True),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("invocation_id", String, ForeignKey("zeek_invocations.id"), nullable=False),
    Column("model_ref", String),
    Column("usage_json", JSON, nullable=False),
)
message_streams = Table(
    "zeek_message_streams",
    metadata,
    Column("attempt_id", String, ForeignKey("zeek_attempts.id"), primary_key=True),
    Column("message_id", String, ForeignKey("zeek_messages.id"), nullable=False, unique=True),
    Column("blocks_json", JSON, nullable=False),
)
stream_fragments = Table(
    "zeek_stream_fragments",
    metadata,
    Column("attempt_id", String, ForeignKey("zeek_attempts.id"), primary_key=True),
    Column("event_key", String, primary_key=True),
    Column("digest", String, nullable=False),
)
