"""Workflow source management uses the same CAS and idempotency contract as other resources."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.agent.api.workflow_runs import WorkflowRunService
from zeekagent.adapters.engines.langgraph.agent.api.workflow_versions import WorkflowVersionService
from zeekagent.adapters.engines.runtime.agent.api.workflows import WorkflowService
from zeekagent.domain.runs import RunAccepted
from zeekagent.domain.workflow_resources import (
    Workflow,
    WorkflowCreate,
    WorkflowPage,
    WorkflowPatch,
    WorkflowRunCreate,
    WorkflowValidation,
    WorkflowValidationResult,
    WorkflowVersion,
    WorkflowVersionCreate,
    WorkflowVersionPage,
)
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Workflows"])


def service(request: Request) -> WorkflowService:
    value: WorkflowService = request.app.state.workflows
    return value


Workflows = Annotated[WorkflowService, Depends(service)]


def versions(request: Request) -> WorkflowVersionService:
    value: WorkflowVersionService = request.app.state.workflow_versions
    return value


Versions = Annotated[WorkflowVersionService, Depends(versions)]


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


@router.post("/workflow-validations", operation_id="validateWorkflow")
async def validate_workflow(
    body: WorkflowValidation, service: Versions
) -> WorkflowValidationResult:
    return await service.validate(body)


@router.get("/workflows/{workflow_id}/versions", operation_id="listWorkflowVersions")
async def list_versions(workflow_id: str, service: Versions, page: Paging) -> WorkflowVersionPage:
    return await service.list(
        workflow_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/workflows/{workflow_id}/versions/{version_id}", operation_id="getWorkflowVersion")
async def get_version(
    workflow_id: str, version_id: str, service: Versions, response: Response
) -> WorkflowVersion:
    version = await service.get(workflow_id, version_id)
    response.headers["ETag"] = f'"{version.version}"'
    return version


@router.post(
    "/workflows/{workflow_id}/versions",
    operation_id="createWorkflowVersion",
    status_code=201,
    response_model=WorkflowVersion,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def create_version(
    workflow_id: str,
    body: WorkflowVersionCreate,
    service: Versions,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.create(workflow_id, body, version, key))


@router.post(
    "/workflows/{workflow_id}/runs",
    operation_id="runWorkflow",
    status_code=202,
    response_model=RunAccepted,
    openapi_extra=IDEMPOTENT,
)
async def run_workflow(
    workflow_id: str, body: WorkflowRunCreate, request: Request, key: IdempotencyKey
) -> JSONResponse:
    service: WorkflowRunService = request.app.state.workflow_runs
    result = await service.create(workflow_id, body, key)
    dispatcher = getattr(request.app.state, "dispatcher", None)
    if dispatcher is not None:
        dispatcher.notify()
    return mutation_response(result)
