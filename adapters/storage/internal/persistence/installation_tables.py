"""Frozen installation plans and independently activated composite packages."""

from sqlalchemy import JSON, Boolean, Column, ForeignKey, Index, String, Table

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata

installation_plans = Table(
    "zeek_installation_plans",
    metadata,
    *resource_columns(),
    Column("kind", String, nullable=False),
    Column("scope_key", String, nullable=False),
    Column("target_name", String, nullable=False),
    Column("target_root", String, nullable=False),
    Column("status", String, nullable=False),
    Column("job_id", String, ForeignKey("zeek_jobs.id")),
    Column("snapshot_json", JSON, nullable=False),
    Column("payload_json", JSON, nullable=False),
)

plugin_installations = Table(
    "zeek_plugin_installations",
    metadata,
    *resource_columns(),
    Column("scope_key", String, nullable=False),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id")),
    Column("name", String, nullable=False),
    Column("root", String, nullable=False),
    Column("environment_id", String),
    Column("plan_id", String, ForeignKey("zeek_installation_plans.id"), nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("deleted", Boolean, nullable=False, server_default="0"),
    Column("snapshot_json", JSON, nullable=False),
)
Index(
    "uq_zeek_plugin_name",
    plugin_installations.c.scope_key,
    plugin_installations.c.name,
    unique=True,
    sqlite_where=plugin_installations.c.deleted.is_(False),
)

plugin_components = Table(
    "zeek_plugin_components",
    metadata,
    Column("plugin_id", String, ForeignKey("zeek_plugin_installations.id"), primary_key=True),
    Column("resource_id", String, ForeignKey("zeek_resource_catalog.id"), primary_key=True),
    Column("enabled", Boolean, nullable=False),
)
