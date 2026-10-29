"""Workspace transfer jobs freeze accepted portable inputs independently of clients."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.jobs import JobAccepted
from zeekagent.domain.workspace_transfer import WorkspaceExport, WorkspaceImport
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)

router = APIRouter(prefix="/api/v1/workspaces", tags=["Workspaces"])


@router.post(
    "/{workspace_id}/imports",
    status_code=202,
    response_model=JobAccepted,
    operation_id="importWorkspace",
    openapi_extra=IDEMPOTENT,
)
async def import_workspace(
    workspace_id: str, body: WorkspaceImport, request: Request, key: IdempotencyKey
) -> JSONResponse:
    result = await request.app.state.workspace_imports.accept(workspace_id, body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)


@router.post(
    "/{workspace_id}/exports",
    status_code=202,
    response_model=JobAccepted,
    operation_id="exportWorkspace",
    openapi_extra=IDEMPOTENT,
)
async def export(
    workspace_id: str, body: WorkspaceExport, request: Request, key: IdempotencyKey
) -> JSONResponse:
    result = await request.app.state.workspace_exports.accept(workspace_id, body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)
