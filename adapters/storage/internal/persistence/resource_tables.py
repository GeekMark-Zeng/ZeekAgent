"""Versioned file resource catalog and explicit activation overrides."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

resource_catalog = Table(
    "zeek_resource_catalog",
    metadata,
    *resource_columns(),
    Column("kind", String, nullable=False),
    Column("root", String),
    Column("relative_path", String),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id")),
    Column("source_scope", String, nullable=False),
    Column("source_key", String, nullable=False),
    Column("entry_json", JSON, nullable=False),
    Column("source_digest", String, nullable=False),
    Column("enabled_override", Boolean),
    Column("deleted", Boolean, nullable=False, server_default="0"),
    Column("snapshot_json", JSON, nullable=False),
)

resource_versions = Table(
    "zeek_resource_versions",
    metadata,
    Column("resource_id", String, ForeignKey("zeek_resource_catalog.id"), primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)
