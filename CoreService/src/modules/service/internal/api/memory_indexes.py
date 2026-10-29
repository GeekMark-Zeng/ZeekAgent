"""Explicit scoped background index maintenance and reconnectable job discovery."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from zeekagent.domain.jobs import Job, JobAccepted, JobStatus
from zeekagent.domain.memory_indexes import IndexName, IndexRebuild, IndexRebuildCancel
from zeekagent.domain.resources import Page
from zeekagent.modules.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)
from zeekagent.modules.service.internal.application.index_rebuild import IndexRebuildService

router = APIRouter(prefix="/api/v1/memory-index-jobs", tags=["Memories"])


@router.post(
    "",
    operation_id="rebuildMemoryIndex",
    response_model=JobAccepted,
    status_code=202,
    openapi_extra=IDEMPOTENT,
)
async def rebuild_memory_index(
    request: Request, body: IndexRebuild, key: IdempotencyKey
) -> JSONResponse:
    service: IndexRebuildService = request.app.state.index_rebuild
    return mutation_response(await service.accept(body, key))


@router.get("", operation_id="listMemoryIndexJobs")
async def list_memory_index_jobs(
    request: Request,
    page: Paging,
    status: JobStatus | None = None,
    index_name: IndexName | None = None,
) -> Page[Job]:
    service: IndexRebuildService = request.app.state.index_rebuild
    return await service.list(
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
        status=status,
        index_name=index_name,
    )


@router.post(
    "/{job_id}/cancel",
    operation_id="cancelMemoryIndexJob",
    response_model=Job,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def cancel_memory_index_job(
    job_id: str,
    request: Request,
    body: IndexRebuildCancel,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    service: IndexRebuildService = request.app.state.index_rebuild
    return mutation_response(await service.cancel(job_id, body, version, key))
