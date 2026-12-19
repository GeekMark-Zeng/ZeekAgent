"""Cached discovery observations remain distinct from executable provider definitions."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.adapters.storage.internal.persistence.tables import metadata

discoveries = Table(
    "zeek_model_discoveries",
    metadata,
    Column("provider_id", String, ForeignKey("zeek_providers.id"), primary_key=True),
    Column("target_digest", String, nullable=False),
    Column("job_ordinal", Integer, nullable=False),
    Column("result_json", JSON, nullable=False),
)
