"""Read complete text artifacts with immutable identity and session ownership checks."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.web_tools import ReadArtifactInput
from zeekagent.persistence.operation_tables import retention_pins


async def read_artifact(
    service: ArtifactService, session_id: str, arguments: dict[str, Any]
) -> dict[str, JsonValue]:
    request = ReadArtifactInput.model_validate(arguments)
    artifact = await service.get(request.artifact_id)
    owned = artifact.origin.get("session_id") == session_id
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
    if not (artifact.media_type.startswith("text/") or artifact.media_type == "application/json"):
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
    end = min(len(text), request.offset + request.max_chars)
    return {
        "artifact_id": artifact.id,
        "digest": artifact.digest,
        "offset": request.offset,
        "text": text[request.offset : end],
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
    }
