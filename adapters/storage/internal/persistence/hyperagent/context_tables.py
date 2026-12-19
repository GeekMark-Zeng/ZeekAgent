"""Local coordination provenance. Source text remains with the resource that owns it."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.tables import metadata

context_decisions = Table(
    "zeek_hyper_context_decisions",
    metadata,
    Column("position", Integer, primary_key=True),
    Column("id", String, nullable=False, unique=True),
    Column("objective_id", String, ForeignKey("zeek_hyper_objectives.id"), nullable=False),
    Column("decision_id", String, nullable=False),
    Column("job_id", String, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("kind", String, nullable=False),
    Column("model_ref", String, nullable=False),
    Column("provider_id", String, nullable=False),
    Column("endpoint_ref", String, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("requirements_revision", Integer, nullable=False),
    Column("control_epoch", Integer, nullable=False),
    Column("context_epoch", Integer, nullable=False),
    Column("source_count", Integer, nullable=False),
    Column("prepared_at", String, nullable=False),
    UniqueConstraint("job_id", "attempt", "model_ref", "provider_id", "endpoint_ref"),
    sqlite_autoincrement=True,
)
Index(
    "ix_hyper_context_epoch",
    context_decisions.c.objective_id,
    context_decisions.c.context_epoch,
    context_decisions.c.position,
)
Index(
    "ix_hyper_context_decision",
    context_decisions.c.objective_id,
    context_decisions.c.decision_id,
    context_decisions.c.position,
)
context_sources = Table(
    "zeek_hyper_context_sources",
    metadata,
    Column(
        "receipt_id",
        String,
        ForeignKey(context_decisions.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("ordinal", Integer, primary_key=True),
    Column("reference", JSON, nullable=False),
)
CONTEXT_TABLES = (context_decisions, context_sources)
