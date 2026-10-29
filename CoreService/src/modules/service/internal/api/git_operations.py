"""Explicit commit and remote synchronization jobs for registered Git targets."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.git_operations import GitOperationCreate
from zeekagent.domain.jobs import JobAccepted
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    IdempotencyKey,
    mutation_response,
)

router = APIRouter(prefix="/api/v1/workspaces", tags=["Git"])


@router.post(
    "/{workspace_id}/git-operations",
    operation_id="createGitOperation",
    status_code=202,
    response_model=JobAccepted,
    openapi_extra=IDEMPOTENT,
)
async def create(
    workspace_id: str, body: GitOperationCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    result = await request.app.state.git_operations.accept(workspace_id, body, key)
    if request.app.state.job_dispatcher is not None:
        request.app.state.job_dispatcher.notify()
    return mutation_response(result)
