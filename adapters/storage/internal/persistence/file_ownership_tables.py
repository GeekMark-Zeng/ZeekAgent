"""Persistent historical file ownership, separate from active write leases."""

from sqlalchemy import Boolean, Column, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

file_ownership = Table(
    "zeek_development_file_ownership",
    metadata,
    Column("development_id", String, primary_key=True),
    Column("root_key", String, primary_key=True),
    Column("path_key", String, primary_key=True),
    Column("path", String, nullable=False),
    Column("task_id", String, nullable=False),
    Column("epoch", Integer, nullable=False, server_default="0"),
    Column("invocation_id", String),
    Column("active", Boolean, nullable=False, server_default="0"),
    Column("main_takeover", Boolean, nullable=False, server_default="0"),
    Column("settled_digest", String),
)

development_baselines = Table(
    "zeek_development_baselines",
    metadata,
    Column("development_id", String, primary_key=True),
    Column("root_key", String, primary_key=True),
    Column("snapshot_id", String, nullable=False),
)
