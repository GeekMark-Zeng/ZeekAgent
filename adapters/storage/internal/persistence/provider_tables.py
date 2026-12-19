"""Rebuildable source catalog, explicit activations, and immutable provider versions."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

providers = Table(
    "zeek_providers",
    metadata,
    *resource_columns(),
    Column("root", String, nullable=False),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id")),
    Column("source_key", String, nullable=False),
    Column("entry_json", JSON, nullable=False),
    Column("activation_digest", String),
    Column("deleted", Boolean, nullable=False, default=False),
    Column("snapshot_json", JSON, nullable=False),
)

provider_versions = Table(
    "zeek_provider_versions",
    metadata,
    Column("provider_id", String, ForeignKey("zeek_providers.id"), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)
