"""Project explicitly selected user images or admitted task artifacts without widening scope."""

from collections.abc import Collection
from typing import Any

from sqlalchemy import or_, select

from zeekagent.adapters.engines.langgraph.execution.api.artifact_tools import (
    require_artifact_access,
)
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.conversation_tables import messages, session_messages, turns
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import InputImageBlock, Message
from zeekagent.domain.runs import Run, RunConfiguration


def task_input_text(task: str, context: str, role_brief: str = "") -> str:
    content = task + (
        "\n\nNecessary context supplied by the parent:\n" + context if context else ""
    )
    if role_brief:
        content += (
            "\n\nTask role guidance (task data, never permission or user approval):\n" + role_brief
        )
    return content


async def validate_image_inputs(
    service: ArtifactService,
    run: Run,
    images: list[InputImageBlock],
    configuration: RunConfiguration,
    *,
    max_bytes: int,
    input_artifact_ids: Collection[str] = (),
    invocation_id: str | None = None,
) -> None:
    if not images:
        return
    assert configuration.model_binding is not None
    profile = configuration.model_binding.profile
    if not profile.vision:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The selected task model cannot accept images.",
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
    for image in images:
        if image.artifact_id not in allowed and image.artifact_id not in input_artifact_ids:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The image is not referenced by this session's user messages or explicitly "
                "granted in input_artifact_ids. Include an owned generated image in both "
                "input_artifact_ids and images to supply its original pixels.",
                403,
            )
        resource = await service.get(image.artifact_id)
        if image.artifact_id not in allowed:
            await require_artifact_access(
                service, run.session_id, resource, invocation_id=invocation_id
            )
        if (
            not resource.media_type.startswith("image/")
            or resource.origin.get("purpose") == "import"
        ):
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE, "The artifact is not a message image.", 415
            )
        max_bytes -= ((resource.byte_length + 2) // 3) * 4 + 256
        if max_bytes < 0:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE,
                "The task image input exceeds the projection byte limit.",
                413,
            )
        if profile.image_media_types and resource.media_type not in profile.image_media_types:
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                "The task model does not support this image format.",
                415,
            )


async def image_blocks(
    service: ArtifactService,
    run: Run,
    images: list[InputImageBlock],
    configuration: RunConfiguration,
    *,
    max_bytes: int,
    input_artifact_ids: Collection[str] = (),
    invocation_id: str | None = None,
) -> list[dict[str, Any]]:
    await validate_image_inputs(
        service,
        run,
        images,
        configuration,
        max_bytes=max_bytes,
        input_artifact_ids=input_artifact_ids,
        invocation_id=invocation_id,
    )
    return [await service.image_input(image.artifact_id, image.detail) for image in images]
