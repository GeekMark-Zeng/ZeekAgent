"""Persistent job payloads, dispatch identities, and recovery policies."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table

from zeekagent.modules.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.modules.storage.internal.persistence.tables import metadata

jobs = Table(
    "zeek_jobs",
    metadata,
    *resource_columns(),
    Column("ordinal", Integer, nullable=False, unique=True),
    Column("kind", String, nullable=False),
    Column("status", String, nullable=False),
    Column("run_id", String, ForeignKey("zeek_runs.id")),
    Column("attempts", Integer, nullable=False),
    Column("worker_token", String),
    Column("recovery_policy", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
queued_jobs_index = Index(
    "ix_zeek_jobs_queued_ordinal", jobs.c.ordinal, sqlite_where=jobs.c.status == "queued"
)
job_state_kind_index = Index("ix_zeek_jobs_status_kind", jobs.c.status, jobs.c.kind)
