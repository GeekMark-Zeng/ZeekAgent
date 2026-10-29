"""Immutable artifact metadata; blob names are derived from verified digests."""

from sqlalchemy import JSON, Column, String, Table

from zeekagent.modules.storage.internal.persistence.tables import metadata

artifacts = Table(
    "zeek_artifacts",
    metadata,
    Column("id", String, primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)
