"""Durable intents for coordinated configuration-file and business-record changes."""

from sqlalchemy import JSON, Boolean, Column, LargeBinary, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

configuration_mutations = Table(
    "zeek_configuration_mutations",
    metadata,
    Column("id", String, primary_key=True),
    Column("state", String, nullable=False),
    Column("pending_path", String, unique=True),
    Column("root", String, nullable=False),
    Column("workspace", Boolean, nullable=False),
    Column("relative_path", String),
    Column("delete_target", Boolean, nullable=False, server_default="0"),
    Column("base_digest", String, nullable=False),
    Column("target_digest", String, nullable=False),
    Column("content", LargeBinary, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("result_json", JSON),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
)
