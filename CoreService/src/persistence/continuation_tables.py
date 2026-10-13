"""A durable continuation queue which retains the existing session execution slot."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.persistence.tables import metadata

run_continuations = Table(
    "zeek_run_continuations",
    metadata,
    Column("run_id", String, ForeignKey("zeek_runs.id"), primary_key=True),
    Column("status", String, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("active_origin_ms", Integer, nullable=False),
)
