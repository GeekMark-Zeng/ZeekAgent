"""Versioned views of source-backed service and workspace settings."""

from sqlalchemy import JSON, Column, String, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import resource_columns
from zeekagent.adapters.storage.internal.persistence.tables import metadata
from zeekagent.domain.settings import SettingsRecord

settings_views = Table(
    "zeek_settings_views",
    metadata,
    *resource_columns(),
    Column("scope_id", String),
    Column("snapshot_json", JSON, nullable=False),
)


async def read_settings_view(connection: AsyncConnection, identifier: str) -> SettingsRecord | None:
    value = await connection.scalar(
        select(settings_views.c.snapshot_json).where(settings_views.c.id == identifier)
    )
    return SettingsRecord.model_validate(value) if value is not None else None
