"""A durable continuation queue which retains the existing session execution slot."""

from sqlalchemy import JSON, Column, ForeignKey, Index, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

run_continuations = Table(
    "zeek_run_continuations",
    metadata,
    Column("run_id", String, ForeignKey("zeek_runs.id"), primary_key=True),
    Column("status", String, nullable=False),
    Column("payload", JSON, nullable=False),
)
queued_continuations_index = Index(
    "ix_zeek_continuations_queued",
    run_continuations.c.run_id,
    sqlite_where=run_continuations.c.status == "queued",
)
