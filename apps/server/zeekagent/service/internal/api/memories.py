"""Explicit memory mutations and scoped search over the authoritative native Store."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.memory.api.memories import MemoryService
from zeekagent.adapters.engines.langgraph.memory.api.memory_extraction import (
    MemoryExtractionService,
)
from zeekagent.domain.jobs import Job, JobStatus
from zeekagent.domain.memories import (
    Memory,
    MemoryCreate,
    MemoryPage,
    MemoryPatch,
    MemorySearch,
    MemorySearchResult,
)
from zeekagent.domain.resources import Page
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Memories"])


def memory_service(request: Request) -> MemoryService:
    service: MemoryService = request.app.state.memories
    return service


Memories = Annotated[MemoryService, Depends(memory_service)]


@router.get("/memory-extraction-jobs", operation_id="listMemoryJobs")
async def list_memory_jobs(
    request: Request, page: Paging, session_id: str | None = None, status: JobStatus | None = None
) -> Page[Job]:
    service: MemoryExtractionService = request.app.state.memory_extraction
    return await service.list(
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
        session_id=session_id,
        status=status,
    )


@router.get("/memories", operation_id="listMemories")
async def list_memories(
    service: Memories, page: Paging, workspace_id: str | None = None
) -> MemoryPage:
    return await service.list_scope(
        "workspace" if workspace_id is not None else "user",
        workspace_id,
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )


@router.post(
    "/memories",
    operation_id="createMemory",
    response_model=Memory,
    status_code=201,
    openapi_extra=IDEMPOTENT,
)
async def create_memory(body: MemoryCreate, service: Memories, key: IdempotencyKey) -> JSONResponse:
    return mutation_response(await service.create(body, key))


@router.get("/memories/{memory_id}", operation_id="getMemory")
async def get_memory(memory_id: str, service: Memories, response: Response) -> Memory:
    memory = await service.get(memory_id)
    response.headers["ETag"] = f'"{memory.version}"'
    return memory


@router.patch(
    "/memories/{memory_id}",
    operation_id="patchMemory",
    response_model=Memory,
    openapi_extra=VERSIONED,
)
async def patch_memory(
    memory_id: str, body: MemoryPatch, service: Memories, version: ResourceVersion
) -> JSONResponse:
    return mutation_response(await service.change(memory_id, version, body))


@router.delete(
    "/memories/{memory_id}", operation_id="deleteMemory", status_code=204, openapi_extra=VERSIONED
)
async def delete_memory(memory_id: str, service: Memories, version: ResourceVersion) -> Response:
    await service.change(memory_id, version, None)
    return Response(status_code=204)


@router.post("/memory-search", operation_id="searchMemories")
async def search_memories(body: MemorySearch, service: Memories) -> MemorySearchResult:
    return await service.search(body)
