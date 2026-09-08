"""Workflow source management uses the same CAS and idempotency contract as other resources."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)
from zeekagent.application.workflows import WorkflowService
from zeekagent.domain.workflow_resources import (
    Workflow,
    WorkflowCreate,
    WorkflowPage,
    WorkflowPatch,
)

router = APIRouter(prefix="/api/v1", tags=["Workflows"])


def service(request: Request) -> WorkflowService:
    value: WorkflowService = request.app.state.workflows
    return value


Workflows = Annotated[WorkflowService, Depends(service)]


@router.get("/workflows", operation_id="listWorkflows")
async def list_workflows(
    service: Workflows, page: Paging, workspace_id: str | None = None
) -> WorkflowPage:
    return await service.list(
        workspace_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.post(
    "/workflows",
    operation_id="createWorkflow",
    status_code=201,
    response_model=Workflow,
    openapi_extra=IDEMPOTENT,
)
async def create_workflow(
    body: WorkflowCreate, service: Workflows, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/workflows/{workflow_id}", operation_id="getWorkflow")
async def get_workflow(workflow_id: str, service: Workflows, response: Response) -> Workflow:
    resource = await service.get(workflow_id)
    response.headers["ETag"] = f'"{resource.version}"'
    return resource


@router.patch(
    "/workflows/{workflow_id}",
    operation_id="patchWorkflow",
    response_model=Workflow,
    openapi_extra=VERSIONED,
)
async def patch_workflow(
    workflow_id: str, body: WorkflowPatch, service: Workflows, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.change(workflow_id, body, version))


@router.delete(
    "/workflows/{workflow_id}",
    operation_id="deleteWorkflow",
    status_code=204,
    openapi_extra=VERSIONED,
)
async def delete_workflow(
    workflow_id: str, service: Workflows, version: ResourceVersion
) -> Response:
    await service.change(workflow_id, None, version)
    return Response(status_code=204)
