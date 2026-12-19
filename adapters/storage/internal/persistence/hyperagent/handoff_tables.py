"""User file designations, authoritative publications, and the exact versions actually read."""

from sqlalchemy import JSON, Column, ForeignKey, Index, Integer, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

file_rules = Table(
    "zeek_hyper_file_rules",
    metadata,
    *resource_columns(),
    Column("objective_id", String, ForeignKey("zeek_hyper_objectives.id"), nullable=False),
    Column("input_id", String, ForeignKey("zeek_hyper_inputs.id"), nullable=False),
    Column("ordinal", Integer, nullable=False),
    Column("producer_workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("recipient_workspace_id", String, ForeignKey("zeek_workspaces.id"), nullable=False),
    Column("path", String, nullable=False),
    Column("required_result", String),
    Column("status", String, nullable=False),
    UniqueConstraint("input_id", "ordinal"),
)
Index(
    "ix_hyper_rules_direction",
    file_rules.c.objective_id,
    file_rules.c.producer_workspace_id,
    file_rules.c.recipient_workspace_id,
    file_rules.c.status,
)

publications = Table(
    "zeek_hyper_output_publications",
    metadata,
    *resource_columns(),
    Column("work_item_id", String, ForeignKey("zeek_hyper_work_items.id"), nullable=False),
    Column("path", String, nullable=False),
    Column("assignment_id", String, nullable=False),
    Column("run_id", String, nullable=False),
    Column("generation", Integer, nullable=False),
    Column("input_revision", Integer, nullable=False),
    Column("artifact_id", String, nullable=False),
    Column("digest", String, nullable=False),
    Column("snapshot_id", String, nullable=False),
    Column("receipt_digest", String, nullable=False),
    Column("allowed_model_routes", JSON, nullable=False),
    UniqueConstraint("work_item_id", "path"),
)

granted_outputs = Table(
    "zeek_hyper_granted_outputs",
    metadata,
    Column("handoff_id", String, ForeignKey("zeek_hyper_handoffs.id"), primary_key=True),
    Column("rule_id", String, ForeignKey(file_rules.c.id), nullable=False),
    Column("rule_version", Integer, nullable=False),
    Column("publication_id", String, ForeignKey(publications.c.id), nullable=False),
    Column("publication_version", Integer, nullable=False),
    Column("input_revision", Integer, nullable=False),
)
Index(
    "ix_hyper_grant_publication",
    granted_outputs.c.publication_id,
    granted_outputs.c.publication_version,
)
Index("ix_hyper_grant_rule", granted_outputs.c.rule_id)

consumptions = Table(
    "zeek_hyper_handoff_reads",
    metadata,
    Column("id", String, primary_key=True),
    Column("handoff_id", String, ForeignKey("zeek_hyper_handoffs.id"), nullable=False),
    Column("run_id", String, nullable=False),
    Column("generation", Integer, nullable=False),
    Column("session_id", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("turn_id", String, nullable=False),
    UniqueConstraint("run_id", "generation", "handoff_id"),
)
Index("ix_hyper_reads_session", consumptions.c.session_id, consumptions.c.handoff_id)
Index("ix_hyper_reads_turn", consumptions.c.turn_id, consumptions.c.handoff_id)

publication_sources = Table(
    "zeek_hyper_publication_sources",
    metadata,
    Column("publication_id", String, ForeignKey(publications.c.id), primary_key=True),
    Column("publication_version", Integer, primary_key=True),
    Column("handoff_id", String, ForeignKey("zeek_hyper_handoffs.id"), primary_key=True),
)
source_dependents = Index(
    "ix_hyper_publication_source",
    publication_sources.c.handoff_id,
    publication_sources.c.publication_id,
    publication_sources.c.publication_version,
)
grant_readers = Index(
    "ix_hyper_grant_readers",
    consumptions.c.handoff_id,
    consumptions.c.turn_id,
    consumptions.c.session_id,
)
HANDOFF_TABLES = (file_rules, publications, granted_outputs, consumptions, publication_sources)
