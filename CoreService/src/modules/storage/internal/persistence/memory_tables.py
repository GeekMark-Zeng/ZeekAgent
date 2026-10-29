"""Memory locators, rebuildable search projections, and replayable Store write intents."""

from sqlalchemy import JSON, Boolean, Column, Index, Integer, String, Table, text

from zeekagent.modules.storage.internal.persistence.tables import metadata

memory_catalog = Table(
    "zeek_memory_catalog",
    metadata,
    Column("id", String, primary_key=True),
    Column("scope", String, nullable=False),
    Column("scope_id", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("deleted", Boolean, nullable=False, server_default="0"),
)

memory_mutations = Table(
    "zeek_memory_mutations",
    metadata,
    Column("id", String, primary_key=True),
    Column("memory_id", String, nullable=False),
    Column("namespace_json", JSON, nullable=False),
    Column("mutation_kind", String, nullable=False),
    Column("payload_json", JSON),
    Column("status", String, nullable=False),
    Column("base_version", Integer),
    Column("response_json", JSON, nullable=False),
    Column("request_json", JSON, nullable=False),
    Column("method", String, nullable=False),
    Column("path", String, nullable=False),
    Column("idempotency_key", String),
)
Index(
    "uq_zeek_memory_pending",
    memory_mutations.c.memory_id,
    unique=True,
    sqlite_where=text("status = 'prepared'"),
)

memory_suppressions = Table(
    "zeek_memory_suppressions",
    metadata,
    Column("id", String, primary_key=True),
    Column("scope", String, nullable=False),
    Column("scope_id", String, nullable=False),
    Column("source_digest", String),
    Column("content_fingerprint", String, nullable=False),
)
