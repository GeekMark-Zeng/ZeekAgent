"""Strict bounded multipart uploads and immutable single-range downloads."""

import re
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from zeekagent.domain.artifacts import Artifact, ArtifactPage, ArtifactUploadMetadata
from zeekagent.domain.errors import ErrorCode, ErrorResponse, ServiceError
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    Paging,
    mutation_response,
)
from zeekagent.modules.storage.api.artifacts import ArtifactService

router = APIRouter(prefix="/api/v1", tags=["Artifacts"])


def artifact_service(request: Request) -> ArtifactService:
    service: ArtifactService = request.app.state.artifacts
    return service


Artifacts = Annotated[ArtifactService, Depends(artifact_service)]
UPLOAD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["file"],
    "properties": {
        "file": {"type": "string", "format": "binary"},
        "purpose": {
            "type": "string",
            "enum": ["message", "import", "evidence"],
            "default": "message",
        },
        "session_id": {"type": "string", "minLength": 1},
        "filename": {"type": "string"},
    },
}


@router.post(
    "/artifacts",
    operation_id="uploadArtifact",
    status_code=201,
    response_model=Artifact,
    openapi_extra={
        **IDEMPOTENT,
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {"schema": UPLOAD_SCHEMA},
            },
        },
    },
)
async def upload_artifact(
    request: Request, service: Artifacts, key: IdempotencyKey
) -> JSONResponse:
    limit = request.app.state.settings.max_request_bytes
    async with request.form(max_files=1, max_fields=3, max_part_size=limit) as form:
        keys = list(form.keys())
        if set(keys) - set(UPLOAD_SCHEMA["properties"]) or any(
            len(form.getlist(k)) != 1 for k in keys
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Unexpected or repeated upload fields.", 422
            )
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ServiceError(ErrorCode.INVALID_REQUEST, "One uploaded file is required.", 422)
        values = {name: value for name, value in form.items() if name != "file"}
        values.setdefault("filename", file.filename or "")
        try:
            metadata = ArtifactUploadMetadata.model_validate(values)
        except ValidationError as exc:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Invalid upload metadata.", 422) from exc
        return mutation_response(
            await service.upload(await file.read(limit + 1), file.content_type or "", metadata, key)
        )


@router.get("/artifacts/{artifact_id}", operation_id="getArtifact")
async def get_artifact(artifact_id: str, service: Artifacts, response: Response) -> Artifact:
    resource = await service.get(artifact_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.get("/runs/{run_id}/artifacts", operation_id="listRunArtifacts")
async def list_artifacts(run_id: str, service: Artifacts, page: Paging) -> ArtifactPage:
    return await service.list_run(
        run_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


def byte_range(value: str, size: int) -> tuple[int, int]:
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", value)
    if match and any(match.groups()) and size:
        first, last = match.groups()
        if max(len(first), len(last)) <= 20:
            start = int(first) if first else max(0, size - int(last))
            end = min(int(last), size - 1) if first and last else size - 1
            if 0 <= start <= end < size:
                return start, end
    raise ServiceError(
        ErrorCode.RANGE_NOT_SATISFIABLE, "A satisfiable single byte range is required.", 416
    )


@router.get(
    "/artifacts/{artifact_id}/content",
    operation_id="getArtifactContent",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        },
        206: {
            "description": "Single byte range.",
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        416: {"model": ErrorResponse},
    },
)
async def get_content(
    artifact_id: str,
    service: Artifacts,
    request: Request,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    resource, data = await service.content(artifact_id)
    headers = {
        "Content-Type": resource.media_type,
        "Accept-Ranges": "bytes",
        "ETag": '"' + resource.digest + '"',
        "Content-Disposition": "attachment; filename*=UTF-8''"
        + quote(resource.filename or resource.id, safe=""),
    }
    status = 200
    if range_header is not None:
        try:
            if len(request.headers.getlist("Range")) != 1:
                raise ServiceError(
                    ErrorCode.RANGE_NOT_SATISFIABLE, "Only one Range header is allowed.", 416
                )
            start, end = byte_range(range_header, len(data))
        except ServiceError as exc:
            return JSONResponse(
                exc.response(request.state.request_id).model_dump(mode="json"),
                status_code=416,
                headers={"Content-Range": f"bytes */{len(data)}"},
            )
        headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
        data = data[start : end + 1]
        status = 206
    return Response(data, status_code=status, headers=headers)
