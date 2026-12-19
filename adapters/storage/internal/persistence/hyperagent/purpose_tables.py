"""Workspace attestations, user decisions and the indexed directory maintenance schedule."""

from sqlalchemy import Column, ForeignKey, Index, Integer, String, Table, Text

from zeekagent.adapters.storage.internal.persistence.tables import metadata

purpose_claims = Table(
    "zeek_workspace_purpose_claims",
    metadata,
    Column("report_id", String, ForeignKey("zeek_hyper_workspace_reports.id"), primary_key=True),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("location_epoch", Integer, nullable=False),
    Column("purpose_revision", Integer, nullable=False),
    Column("suggestion_id", String, nullable=False),
    Column("fact_digest", String, nullable=False),
    Column("description", Text, nullable=False),
)
Index(
    "ix_workspace_purpose_scope",
    purpose_claims.c.workspace_id,
    purpose_claims.c.location_epoch,
    purpose_claims.c.purpose_revision,
    purpose_claims.c.suggestion_id,
)

purpose_decisions = Table(
    "zeek_workspace_purpose_decisions",
    metadata,
    Column("suggestion_id", String, primary_key=True),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column(
        "source_id", String, ForeignKey("zeek_workspace_purpose_claims.report_id"), nullable=False
    ),
    Column("source_version", Integer, nullable=False),
    Column("source_digest", String, nullable=False),
    Column("request_epoch", String, nullable=False),
    Column("request_version", Integer, nullable=False),
    Column("decision", String, nullable=False),
    Column("workspace_version", Integer, nullable=False),
    Column("applied_revision", Integer),
    Column("decided_at", String, nullable=False),
)

profile_checks = Table(
    "zeek_workspace_profile_checks",
    metadata,
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id"), primary_key=True),
    Column("location_epoch", Integer, nullable=False),
    Column("last_activity_at", String),
    Column("due_at", String),
    Column("checked_at", String),
    Column("checked_revision", Integer),
    Column("checked_state", String),
    Column("checked_source_id", String),
)
Index(
    "ix_workspace_profile_due",
    profile_checks.c.due_at,
    profile_checks.c.workspace_id,
    sqlite_where=profile_checks.c.due_at.is_not(None),
)

PROFILE_TABLES = (purpose_claims, purpose_decisions, profile_checks)
