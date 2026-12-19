"""Image inputs of the exact native turn selected for a work-item continuation."""

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.conversation_tables import turns
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.errors import ErrorCode, ServiceError


async def required_image_types(connection: AsyncConnection, run: str) -> tuple[str, ...]:
    blocks = func.json_each(turns.c.input_json, "$.content_blocks").table_valued("value")
    images = await connection.scalars(
        select(artifacts.c.snapshot_json["media_type"].as_string())
        .distinct()
        .select_from(
            runs.join(turns, turns.c.id == runs.c.turn_id)
            .join(blocks, true())
            .outerjoin(
                artifacts, artifacts.c.id == func.json_extract(blocks.c.value, "$.artifact_id")
            )
        )
        .where(runs.c.id == run, func.json_extract(blocks.c.value, "$.type") == "image")
    )
    types = []
    for media_type in images:
        if not media_type:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "A required source image is unavailable.",
                409,
                details={"reason": "receiver_image_unavailable"},
            )
        types.append(media_type)
    return tuple(sorted(types))
