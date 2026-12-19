"""Side-effect state, stable action keys, and protected reconciliation evidence."""

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    and_,
)

from zeekagent.adapters.storage.internal.persistence.tables import metadata

operations = Table(
    "zeek_operations",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("owner_key", String, nullable=False),
    Column("logical_key", String, nullable=False),
    Column("run_id", String, ForeignKey("zeek_runs.id")),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("status", String, nullable=False),
    Column("claim_token", String),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("owner_key", "logical_key", name="uq_zeek_operation_identity"),
)

operation_resolutions = Table(
    "zeek_operation_resolutions",
    metadata,
    Column("id", String, primary_key=True),
    Column("operation_id", String, ForeignKey("zeek_operations.id"), nullable=False),
    Column("request_json", JSON, nullable=False),
)

unknown_run_operations = Index(
    "ix_zeek_unknown_run_operations",
    operations.c.run_id,
    operations.c.id,
    sqlite_where=operations.c.status == "unknown",
)

running_run_operations = Index(
    "ix_zeek_running_run_operations",
    operations.c.run_id,
    sqlite_where=operations.c.status == "running",
)

retention_pins = Table(
    "zeek_retention_pins",
    metadata,
    Column("target_kind", String, primary_key=True),
    Column("target_id", String, primary_key=True),
    Column("owner_kind", String, primary_key=True),
    Column("owner_id", String, primary_key=True),
    Column("reason", String, nullable=False),
)
browser_evidence_by_operation = Index(
    "ix_zeek_browser_evidence_by_operation",
    retention_pins.c.owner_id,
    retention_pins.c.target_id,
    sqlite_where=and_(
        retention_pins.c.target_kind == "artifact",
        retention_pins.c.owner_kind == "operation",
        retention_pins.c.reason == "Fixed browser SDK evidence",
    ),
)
