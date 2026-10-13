"""Project only explicitly selected, session-referenced images into a specialist input."""

from typing import Any

from sqlalchemy import or_, select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import InputImageBlock, Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.persistence.conversation_tables import messages, session_messages, turns
from zeekagent.persistence.history_queries import message_view


async def image_blocks(
    service: ArtifactService,
    run: Run,
    images: list[InputImageBlock],
    configuration: RunConfiguration,
    *,
    max_bytes: int,
) -> list[dict[str, Any]]:
    if not images:
        return []
    assert configuration.model_binding is not None
    profile = configuration.model_binding.profile
    if not profile.vision:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The selected specialist model cannot accept images.",
            422,
        )
    async with service.database.engine.connect() as connection:
        ordinal = await connection.scalar(select(turns.c.ordinal).where(turns.c.id == run.turn_id))
        future = select(turns.c.id).where(
            turns.c.session_id == run.session_id, turns.c.ordinal > ordinal
        )
        values = list(
            (
                await connection.scalars(
                    message_view(run.session_id, role="user").where(
                        session_messages.c.context_epoch == configuration.context_epoch,
                        or_(messages.c.turn_id.is_(None), messages.c.turn_id.not_in(future)),
                    )
                )
            ).all()
        )
    allowed = {
        block.artifact_id
        for value in values
        for block in Message.model_validate(value).content_blocks
        if block.type == "image"
    }
    result = []
    for image in images:
        if image.artifact_id not in allowed:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The image is not referenced by this session's user messages.",
                403,
            )
        resource = await service.get(image.artifact_id)
        max_bytes -= ((resource.byte_length + 2) // 3) * 4 + 256
        if max_bytes < 0:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "The specialist image input exceeds the projection byte limit.",
                413,
            )
        if profile.image_media_types and resource.media_type not in profile.image_media_types:
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                "The specialist model does not support this image format.",
                415,
            )
        result.append(await service.image_input(image.artifact_id, image.detail))
    return result
