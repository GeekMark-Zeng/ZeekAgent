"""Pending reviews, first valid decisions, and revocable grants."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.tables import metadata

approvals = Table(
    "zeek_approvals",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("operation_id", String, ForeignKey("zeek_operations.id"), nullable=False),
    Column("request_version", Integer, nullable=False),
    Column("run_id", String, ForeignKey("zeek_runs.id")),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("status", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    Column("decision_json", JSON),
    UniqueConstraint("operation_id", "request_version", name="uq_zeek_approval_request"),
)
pending_run_reviews = Index(
    "ix_zeek_pending_approval_run", approvals.c.run_id, sqlite_where=approvals.c.status == "pending"
)

grants = Table(
    "zeek_grants",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("scope", String, nullable=False),
    Column("scope_id", String, nullable=False),
    Column("fingerprint", String, nullable=False),
    Column("source_grant_id", String, ForeignKey("zeek_grants.id")),
    Column("snapshot_json", JSON, nullable=False),
)
