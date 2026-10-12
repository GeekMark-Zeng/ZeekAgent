"""Exact pending effects transferred between frozen execution segments."""

from sqlalchemy import Column, ForeignKey, String, Table

from zeekagent.persistence.tables import metadata

mode_handoff_intents = Table(
    "zeek_mode_handoff_intents",
    metadata,
    Column("operation_id", String, ForeignKey("zeek_operations.id"), primary_key=True),
    Column("source_operation_id", String, ForeignKey("zeek_operations.id"), nullable=False),
    Column("source_approval_id", String, ForeignKey("zeek_approvals.id"), nullable=False),
    Column("approval_id", String, ForeignKey("zeek_approvals.id"), nullable=False),
    Column("source_run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("target_run_id", String, ForeignKey("zeek_runs.id"), nullable=False, index=True),
    Column("action_digest", String, nullable=False),
    Column("bound_key", String),
)
