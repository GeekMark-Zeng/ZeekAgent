"""Index reusable summary artifacts without replacing canonical history or framework state."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Index, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

context_summaries = Table(
    "zeek_context_summaries",
    metadata,
    Column("artifact_id", String, ForeignKey("zeek_artifacts.id"), primary_key=True),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("context_epoch", Integer, nullable=False),
    Column("kind", String, nullable=False),
    Column("active", Boolean, nullable=False, server_default="0"),
    Column("created_at", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
Index(
    "ix_zeek_context_summary_scope",
    context_summaries.c.session_id,
    context_summaries.c.context_epoch,
)
