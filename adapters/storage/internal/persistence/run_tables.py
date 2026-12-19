"""Persistent run scheduling facts and immutable configuration snapshots."""

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
)

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

config_snapshots = Table(
    "zeek_config_snapshots",
    metadata,
    Column("id", String, primary_key=True),
    Column("digest", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    Column("created_at", String, nullable=False),
)
graph_threads = Table(
    "zeek_graph_threads",
    metadata,
    Column("thread_id", String, primary_key=True),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("graph_version", String, nullable=False),
    Column("config_digest", String, nullable=False),
    Column("status", String, nullable=False),
)
runs = Table(
    "zeek_runs",
    metadata,
    *resource_columns(),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("turn_id", String, ForeignKey("zeek_turns.id"), nullable=False),
    Column("thread_id", String, ForeignKey("zeek_graph_threads.thread_id"), nullable=False),
    Column("config_snapshot_id", String, ForeignKey("zeek_config_snapshots.id"), nullable=False),
    Column("generation", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("slot_session_id", String, ForeignKey("zeek_sessions.id"), unique=True),
    Column("worker_owner", String),
    Column("active_since", String),
    Column("clock_epoch", String),
    Column("clock_last_ns", BigInteger),
    Column("snapshot_json", JSON, nullable=False),
    CheckConstraint(
        "slot_session_id IS NULL OR slot_session_id = session_id", name="ck_zeek_run_slot_owner"
    ),
    CheckConstraint(
        "status NOT IN ('queued','succeeded','failed','cancelled') OR slot_session_id IS NULL",
        name="ck_zeek_run_slot_state",
    ),
)
Index("ix_zeek_runs_queue", runs.c.status, runs.c.created_at)
queued_session_runs_index = Index(
    "ix_zeek_runs_queued_session",
    runs.c.session_id,
    runs.c.turn_id,
    sqlite_where=runs.c.status == "queued",
)
Index("ix_zeek_runs_turn", runs.c.turn_id, runs.c.created_at)

run_inputs = Table(
    "zeek_run_inputs",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("status", String, nullable=False),
    Column("expected_generation", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
Index("ix_zeek_run_inputs_pending", run_inputs.c.run_id, run_inputs.c.status)

task_constraints = Table(
    "zeek_task_constraints",
    metadata,
    Column("scope_id", String, primary_key=True),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)

run_questions = Table(
    "zeek_run_questions",
    metadata,
    *resource_columns(),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("generation", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("prompt", String, nullable=False),
    Column("input_schema", JSON, nullable=False),
    Column("reason", String, nullable=False),
    Column("input_id", String, ForeignKey("zeek_run_inputs.id")),
)
pending_run_questions = Index(
    "ix_zeek_pending_question_run",
    run_questions.c.run_id,
    run_questions.c.generation,
    sqlite_where=run_questions.c.status == "pending",
)
