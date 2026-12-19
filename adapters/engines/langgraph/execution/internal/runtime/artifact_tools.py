"""Read immutable text and image evidence with session and task ownership checks."""

from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.operation_tables import retention_pins
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ModelProfile
from zeekagent.domain.web_tools import ReadArtifactInput


async def registered_process_output(
    service: ArtifactService, session_id: str, artifact: Artifact
) -> bool:
    """Resolve output ownership through its durable process, never origin claims alone."""
    origin = artifact.origin
    stream = origin.get("stream")
    if (
        origin.get("kind") != "process"
        or origin.get("complete") is not True
        or origin.get("purpose") == "import"
        or stream not in ("stdout", "stderr")
        or not isinstance(origin.get("process_id"), str)
        or not isinstance(origin.get("run_id"), str)
    ):
        return False
    async with service.database.engine.connect() as connection:
        return (
            await connection.scalar(
                select(processes.c.id)
                .join(runs, processes.c.run_id == runs.c.id)
                .where(
                    processes.c.id == origin["process_id"],
                    processes.c.run_id == origin["run_id"],
                    runs.c.session_id == session_id,
                    processes.c.snapshot_json[str(stream) + "_artifact_id"].as_string()
                    == artifact.id,
                )
            )
            is not None
        )


async def require_artifact_access(
    service: ArtifactService,
    session_id: str,
    artifact: Artifact,
    *,
    invocation_id: str | None = None,
) -> bool:
    if artifact.origin.get("purpose") == "task_history":
        async with service.database.engine.connect() as connection:
            caller = await get_invocation(connection, invocation_id) if invocation_id else None
            owner_id = artifact.origin.get("invocation_id")
            owner = (
                await get_invocation(connection, owner_id) if isinstance(owner_id, str) else None
            )
        if (
            caller is None
            or owner is None
            or caller.is_nested
            or owner.is_nested
            or caller.run_id != owner.run_id
            or caller.generation != owner.generation
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Task history is available only to the owning main execution.",
                403,
            )
    process_output = await registered_process_output(service, session_id, artifact)
    owned = artifact.origin.get("session_id") == session_id or process_output
    if not owned and artifact.origin.get("purpose") != "import":
        async with service.database.engine.connect() as connection:
            owned = (
                await connection.scalar(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.target_kind == "artifact",
                        retention_pins.c.target_id == artifact.id,
                        retention_pins.c.owner_kind == "session",
                        retention_pins.c.owner_id == session_id,
                    )
                )
                is not None
            )
    if not owned or artifact.origin.get("purpose") == "import":
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The artifact belongs to another scope.", 403
        )
    from .task_artifact_scope import (
        require_task_artifact,
    )

    await require_task_artifact(service, artifact, invocation_id)
    return process_output


async def read_artifact(
    service: ArtifactService,
    session_id: str,
    arguments: dict[str, Any],
    *,
    invocation_id: str | None = None,
    image_profile: ModelProfile | None = None,
    test_revision: Callable[[Artifact], Awaitable[bool]] | None = None,
) -> dict[str, JsonValue]:
    request = ReadArtifactInput.model_validate(arguments)
    try:
        artifact = await service.get(request.artifact_id)
    except ServiceError as error:
        if error.code != ErrorCode.RESOURCE_NOT_FOUND:
            raise
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND,
            "Artifact not found. Copy artifact_id, stdout_artifact_id or stderr_artifact_id "
            "from the owned tool result. A process ID cannot become an artifact ID by "
            "changing its prefix; use get_process for process details when available.",
            404,
        ) from None
    process_output = await require_artifact_access(
        service, session_id, artifact, invocation_id=invocation_id
    )
    if artifact.media_type.startswith("image/") and image_profile is not None:
        if not image_profile.vision:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The selected model cannot inspect image artifacts.",
                422,
            )
        if (
            image_profile.image_media_types
            and artifact.media_type not in image_profile.image_media_types
        ):
            raise ServiceError(
                ErrorCode.UNSUPPORTED_MEDIA_TYPE,
                "The selected model does not support this image format.",
                415,
            )
        if request.offset != 0 or request.max_chars is not None:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Images are read whole; omit offset and max_chars for an image artifact.",
                422,
            )
        return {
            "artifact_id": artifact.id,
            "digest": artifact.digest,
            "media_type": artifact.media_type,
            "byte_length": artifact.byte_length,
            "image": await service.image_input(artifact.id, "high"),
        }
    if not (
        artifact.media_type.startswith("text/")
        or artifact.media_type == "application/json"
        or (process_output and artifact.media_type == "application/octet-stream")
        or (
            artifact.media_type == "application/octet-stream"
            and test_revision is not None
            and await test_revision(artifact)
        )
    ):
        raise ServiceError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE, "This artifact is not readable text.", 415
        )
    _, data = await service.content(artifact.id)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ServiceError(
            ErrorCode.UNSUPPORTED_MEDIA_TYPE, "The artifact is not UTF-8 text.", 415
        ) from None
    if request.offset > len(text):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The offset exceeds total_chars; use the returned next_offset.",
            422,
        )
    page_size = request.max_chars if request.max_chars is not None else 16384
    end = min(len(text), request.offset + page_size)
    return {
        "artifact_id": artifact.id,
        "digest": artifact.digest,
        "offset": request.offset,
        "text": text[request.offset : end],
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
    }
