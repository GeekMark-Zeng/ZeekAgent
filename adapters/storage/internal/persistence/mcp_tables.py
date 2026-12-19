"""Session-owned MCP connections and the server catalog approved by the user."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, String, Table, UniqueConstraint

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

mcp_connections = Table(
    "zeek_mcp_connections",
    metadata,
    *resource_columns(),
    Column("server_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("status", String, nullable=False),
    Column("server_digest", String, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("server_id", "session_id", name="uq_zeek_mcp_session_server"),
)

mcp_tools = Table(
    "zeek_mcp_tools",
    metadata,
    *resource_columns(),
    Column("server_id", String, ForeignKey("zeek_resource_catalog.id"), nullable=False),
    Column("name", String, nullable=False),
    Column("catalog_digest", String, nullable=False),
    Column("deleted", Boolean, nullable=False, server_default="0"),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("server_id", "name", name="uq_zeek_mcp_tool_name"),
)
