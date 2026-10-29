"""Versioned views of source-backed service and workspace settings."""

from sqlalchemy import JSON, Column, String, Table

from zeekagent.modules.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.modules.storage.internal.persistence.tables import metadata

settings_views = Table(
    "zeek_settings_views",
    metadata,
    *resource_columns(),
    Column("scope_id", String),
    Column("snapshot_json", JSON, nullable=False),
)
