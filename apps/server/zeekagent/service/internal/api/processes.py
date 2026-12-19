"""Read managed command processes and request noninteractive tree termination."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.execution.api.processes import (
    ProcessService,
    browser_screenshots,
)
from zeekagent.domain.browser_screenshots import BrowserScreenshots
from zeekagent.domain.processes import Process, ProcessPage, ProcessStop
from zeekagent.service.internal.api.dependencies import (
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


@router.get(
    "/processes/{process_id}/browser-screenshots",
    operation_id="listProcessBrowserScreenshots",
    summary="List original screenshots from a completed browser report",
)
async def process_screenshots(
    process_id: str,
    run_id: str,
    session_id: str,
    generation: Annotated[int, Query(ge=1)],
    report_id: str,
    service: Processes,
    response: Response,
) -> BrowserScreenshots:
    response.headers["Cache-Control"] = "no-store"
    return await browser_screenshots(
        service.artifacts, process_id, run_id, session_id, generation, report_id
    )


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
