"""Encrypted credential payloads and scope-bound reference metadata."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, LargeBinary, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

credentials = Table(
    "zeek_credentials",
    metadata,
    *resource_columns(),
    Column("source", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("scope", String, nullable=False),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id")),
    Column("env_var", String),
    Column("key_id", String),
    Column("format_version", Integer, nullable=False, server_default="1"),
    Column("ciphertext", LargeBinary),
    Column("snapshot_json", JSON, nullable=False),
    Column("revoked_at", String),
)
