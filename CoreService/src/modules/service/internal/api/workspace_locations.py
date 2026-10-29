"""Workspace directory checks and explicit reassociation over the public service API."""

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.resources import Workspace
from zeekagent.domain.workspace_locations import WorkspaceAvailability, WorkspaceReassociate
from zeekagent.modules.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.modules.service.internal.application.workspace_locations import (
    WorkspaceLocationService,
)

router = APIRouter(prefix="/api/v1/workspaces", tags=["Workspaces"])


@router.get("/{workspace_id}/availability", operation_id="getWorkspaceAvailability")
async def availability(
    workspace_id: str, request: Request, response: Response
) -> WorkspaceAvailability:
    response.headers["Cache-Control"] = "no-store"
    return await WorkspaceLocationService(request.app.state.working_copies).availability(
        workspace_id
    )


@router.post(
    "/{workspace_id}/reassociate",
    operation_id="reassociateWorkspace",
    response_model=Workspace,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def reassociate(
    workspace_id: str,
    body: WorkspaceReassociate,
    request: Request,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(
        await WorkspaceLocationService(request.app.state.working_copies).reassociate(
            workspace_id, body, version, key
        )
    )
