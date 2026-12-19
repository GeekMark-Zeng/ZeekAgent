"""Immutable artifact metadata; blob names are derived from verified digests."""

from sqlalchemy import JSON, Column, Index, String, Table, func, literal_column

from zeekagent.adapters.storage.internal.persistence.tables import metadata

artifacts = Table(
    "zeek_artifacts",
    metadata,
    Column("id", String, primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)

# Use the identical literal JSON path in the index and bound read queries.
artifact_snapshot_id = func.json_extract(
    artifacts.c.snapshot_json, literal_column("'$.origin.snapshot_id'"), type_=String
)
snapshot_lookup_index = Index(
    "ix_zeek_artifacts_snapshot_id",
    artifact_snapshot_id,
    sqlite_where=artifact_snapshot_id.is_not(None),
)
