"""Retain one observed input projection per native model attempt."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

contexts = Table(
    "zeek_contexts",
    metadata,
    Column("ordinal", Integer, primary_key=True, autoincrement=True),
    Column("id", String, unique=True, nullable=False),
    Column("version", Integer, nullable=False),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("invocation_id", String, ForeignKey("zeek_invocations.id"), nullable=False),
    Column("attempt_id", String, ForeignKey("zeek_attempts.id"), nullable=False, unique=True),
    Column("context_epoch", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
Index(
    "ix_zeek_context_session", contexts.c.session_id, contexts.c.context_epoch, contexts.c.ordinal
)
Index("ix_zeek_context_invocation", contexts.c.invocation_id, contexts.c.ordinal)
