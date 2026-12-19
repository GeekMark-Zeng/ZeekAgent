"""Bind encrypted native OAuth credentials to an immutable MCP source identity."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

oauth_credentials = Table(
    "zeek_oauth_credentials",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False, server_default="1"),
    Column("server_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("config_digest", String, nullable=False),
    Column("client_credential_id", String, ForeignKey("zeek_credentials.id")),
    Column("token_credential_id", String, ForeignKey("zeek_credentials.id")),
    Column("metadata_json", JSON),
)

authorizations = Table(
    "zeek_authorizations",
    metadata,
    *resource_columns(),
    Column("server_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("callback_alias", String, nullable=False, index=True),
    Column("state_digest", String),
    Column("callback_used", Boolean, nullable=False, server_default="0"),
    Column("status", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
