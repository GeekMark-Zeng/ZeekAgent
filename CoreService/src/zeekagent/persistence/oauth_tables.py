"""Bind encrypted native OAuth credentials to an immutable MCP source identity."""

from sqlalchemy import Column, ForeignKey, Integer, String, Table

from zeekagent.persistence.tables import metadata

oauth_credentials = Table(
    "zeek_oauth_credentials",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False, server_default="1"),
    Column("server_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("config_digest", String, nullable=False),
    Column("client_credential_id", String, ForeignKey("zeek_credentials.id")),
    Column("token_credential_id", String, ForeignKey("zeek_credentials.id")),
)
