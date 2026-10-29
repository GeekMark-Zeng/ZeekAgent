"""Read the immutable input frozen for a checkpoint continuation."""

from typing import Any

from sqlalchemy import select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.replays import ResumePreview
from zeekagent.modules.storage.internal.persistence.replay_tables import replay_previews
from zeekagent.modules.storage.internal.persistence.transactions import Database


async def read_preview(database: Database, identifier: str) -> tuple[ResumePreview, dict[str, Any]]:
    async with database.engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    select(replay_previews).where(replay_previews.c.id == identifier)
                )
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The frozen replay input is unavailable.", 409
        )
    return ResumePreview.model_validate(row["snapshot_json"]), row["payload_json"]
