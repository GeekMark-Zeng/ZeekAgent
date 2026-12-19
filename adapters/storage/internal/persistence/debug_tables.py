"""Per-run debugger preferences, separate from immutable execution configuration."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.tables import metadata

workflow_debug = Table(
    "zeek_workflow_debug",
    metadata,
    Column("run_id", ForeignKey("zeek_runs.id"), primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)

workflow_edits = Table(
    "zeek_workflow_edits",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, ForeignKey("zeek_runs.id"), nullable=False),
    Column("key", String, nullable=False),
    Column("request_hash", String, nullable=False),
    Column("status", String, nullable=False),
    Column("payload", JSON, nullable=False),
    UniqueConstraint("run_id", "key", name="uq_zeek_workflow_edit_key"),
)
