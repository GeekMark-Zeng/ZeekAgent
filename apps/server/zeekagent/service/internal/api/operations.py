"""Read durable operation state and explicitly reconcile evidence-backed unknown outcomes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.domain.operations import (
    Digest,
    Operation,
    OperationPage,
    OperationResolution,
    UnknownOperationPage,
)
from zeekagent.service.internal.api.dependencies import (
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


@router.get(
    "/sessions/{session_id}/runs/{run_id}/unknown-operations",
    operation_id="listRunUnknownOperations",
)
async def list_pending(
    session_id: str,
    run_id: str,
    service: Operations,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=256)] = None,
) -> UnknownOperationPage:
    response.headers["Cache-Control"] = "no-store"
    return await service.recovery.list(session_id, run_id, limit, cursor)


@router.get(
    "/sessions/{session_id}/runs/{run_id}/unknown-operations/{operation_id}",
    operation_id="getRunUnknownOperation",
)
async def pending_source(
    session_id: str,
    run_id: str,
    operation_id: str,
    service: Operations,
    response: Response,
    generation: Annotated[int, Query(ge=1)],
    version: Annotated[int, Query(ge=1)],
    action_digest: Digest,
    database_epoch: Annotated[str, Query(min_length=1)],
) -> Operation:
    item = await service.recovery.get(
        session_id,
        run_id,
        operation_id,
        generation=generation,
        version=version,
        action_digest=action_digest,
        database_epoch=database_epoch,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{item.version}"'
    return item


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
