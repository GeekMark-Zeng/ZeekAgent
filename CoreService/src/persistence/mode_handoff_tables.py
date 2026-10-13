"""One durable handoff per source execution; target creation is transactional and replayable."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.persistence.run_tables import runs
from zeekagent.persistence.tables import metadata

mode_handoffs = Table(
    "zeek_mode_handoffs",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("source_run_id", String, ForeignKey(runs.c.id), nullable=False, unique=True),
    Column("session_id", String, nullable=False, index=True),
    Column("development_id", String, nullable=False),
    Column("status", String, nullable=False),
    Column("target_configuration", JSON, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
)
