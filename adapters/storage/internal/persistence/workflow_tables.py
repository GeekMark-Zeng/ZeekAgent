"""Immutable workflow compilation snapshots and their retained resource references."""

from sqlalchemy import JSON, Column, ForeignKey, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

workflow_versions = Table(
    "zeek_workflow_versions",
    metadata,
    *resource_columns(),
    Column("workflow_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("document_digest", String, nullable=False),
    Column("compiled_graph_digest", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    Column("dependencies_json", JSON, nullable=False),
    UniqueConstraint("workflow_id", "version", name="uq_zeek_workflow_version_number"),
    UniqueConstraint("workflow_id", "compiled_graph_digest", name="uq_zeek_workflow_compilation"),
)

workflow_dependencies = Table(
    "zeek_workflow_dependencies",
    metadata,
    Column("version_id", String, ForeignKey("zeek_workflow_versions.id"), primary_key=True),
    Column("resource_kind", String, primary_key=True),
    Column("resource_id", String, primary_key=True),
    Column("digest", String, nullable=False),
)
