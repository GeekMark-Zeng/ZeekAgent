"""Pin snapshots survive epoch changes while each session owns one CAS revision."""

from sqlalchemy import JSON, Column, ForeignKey, Integer, String, Table

from zeekagent.persistence.tables import metadata

context_pin_sets = Table(
    "zeek_context_pin_sets",
    metadata,
    Column("session_id", String, ForeignKey("zeek_sessions.id"), primary_key=True),
    Column("context_epoch", Integer, primary_key=True),
    Column("snapshot_json", JSON, nullable=False),
)
