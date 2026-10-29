"""Accept immutable conversation export jobs."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.exports import ExportOptions
from zeekagent.domain.jobs import JobAccepted
from zeekagent.domain.shares import ShareCreate, SharePreview, SharePreviewCreate
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)
from zeekagent.modules.service.internal.application.exports import ExportService
from zeekagent.modules.service.internal.application.share_previews import SharePreviewService

router = APIRouter(prefix="/api/v1", tags=["Exports"])


@router.post(
    "/sessions/{session_id}/exports",
    operation_id="exportSession",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
)
async def export_session(
    session_id: str, body: ExportOptions, request: Request, key: IdempotencyKey
) -> JSONResponse:
    service: ExportService = request.app.state.exports
    result = await service.accept(session_id, body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)


@router.post(
    "/sessions/{session_id}/share-previews",
    operation_id="previewShare",
    status_code=201,
    response_model=SharePreview,
    openapi_extra=IDEMPOTENT,
)
async def preview_share(
    session_id: str, body: SharePreviewCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    service: SharePreviewService = request.app.state.share_previews
    return mutation_response(await service.create(session_id, body, key))


@router.post(
    "/sessions/{session_id}/shares",
    operation_id="createShare",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
)
async def create_share(
    session_id: str, body: ShareCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    service: SharePreviewService = request.app.state.share_previews
    result = await service.accept(session_id, body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)
