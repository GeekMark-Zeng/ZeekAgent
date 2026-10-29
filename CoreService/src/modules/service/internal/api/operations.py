"""Read durable operation state and explicitly reconcile evidence-backed unknown outcomes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.operations import Operation, OperationPage, OperationResolution
from zeekagent.modules.execution.api.operations import OperationService
from zeekagent.modules.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Operations"])


def operation_service(request: Request) -> OperationService:
    service: OperationService = request.app.state.operations
    return service


Operations = Annotated[OperationService, Depends(operation_service)]


@router.get("/runs/{run_id}/operations", operation_id="listRunOperations")
async def list_operations(run_id: str, service: Operations, page: Paging) -> OperationPage:
    return await service.list_run(
        run_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/jobs/{job_id}/operations", operation_id="listJobOperations")
async def list_job_operations(job_id: str, service: Operations, page: Paging) -> OperationPage:
    return await service.list_job(
        job_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/operations/{operation_id}", operation_id="getOperation")
async def get_operation(operation_id: str, service: Operations, response: Response) -> Operation:
    operation = await service.get(operation_id)
    response.headers["ETag"] = f'"{operation.version}"'
    return operation


@router.post(
    "/operations/{operation_id}/resolutions",
    operation_id="resolveOperation",
    response_model=Operation,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resolve_operation(
    operation_id: str,
    body: OperationResolution,
    service: Operations,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.resolve(operation_id, body, version, key))
