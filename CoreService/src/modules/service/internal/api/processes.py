"""Read managed command processes and request noninteractive tree termination."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.domain.processes import Process, ProcessPage, ProcessStop
from zeekagent.modules.execution.api.processes import ProcessService
from zeekagent.modules.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Processes"])


def process_service(request: Request) -> ProcessService:
    service: ProcessService = request.app.state.processes
    return service


Processes = Annotated[ProcessService, Depends(process_service)]


@router.get("/runs/{run_id}/processes", operation_id="listRunProcesses")
async def list_processes(run_id: str, service: Processes, page: Paging) -> ProcessPage:
    return await service.list_run(
        run_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get("/processes/{process_id}", operation_id="getProcess")
async def get_process(process_id: str, service: Processes, response: Response) -> Process:
    result = await service.get(process_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.post(
    "/processes/{process_id}/stop",
    operation_id="stopProcess",
    status_code=202,
    response_model=Process,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def stop_process(
    process_id: str,
    body: ProcessStop,
    service: Processes,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.stop(process_id, body, version, key))
