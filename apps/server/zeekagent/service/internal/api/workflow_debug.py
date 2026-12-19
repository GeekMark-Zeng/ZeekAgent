"""Workflow state inspection, native breakpoints, and durable single-step admission."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.agent.api.workflow_debug import WorkflowDebugService
from zeekagent.domain.runs import RunAccepted
from zeekagent.domain.workflow_debug import (
    BreakpointSet,
    BreakpointsUpdate,
    DebugState,
    DebugStep,
    DebugUpdate,
)
from zeekagent.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    mutation_response,
)
from zeekagent.service.internal.api.runs import Dispatch

router = APIRouter(prefix="/api/v1/runs/{run_id}/debug", tags=["Debug"])


def service(request: Request) -> WorkflowDebugService:
    return WorkflowDebugService(
        request.app.state.runs,
        request.app.state.workflow_versions,
        request.app.state.connections.saver,
    )


Debug = Annotated[WorkflowDebugService, Depends(service)]


@router.get("/state", operation_id="getDebugState")
async def state(
    run_id: str,
    service: Debug,
    graph_path: Annotated[list[str] | None, Query()] = None,
    checkpoint_id: str | None = None,
) -> DebugState:
    return await service.inspect(run_id, graph_path or [], checkpoint_id)


@router.get("/breakpoints", operation_id="getBreakpoints")
async def breakpoints(run_id: str, service: Debug, response: Response) -> BreakpointSet:
    result = await service.breakpoints(run_id)
    response.headers["ETag"] = f'"{result.version}"'
    return result


@router.put(
    "/breakpoints",
    operation_id="setBreakpoints",
    response_model=BreakpointSet,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def replace(
    run_id: str,
    body: BreakpointsUpdate,
    service: Debug,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    return mutation_response(await service.replace(run_id, body, version, key))


@router.post(
    "/step",
    operation_id="stepWorkflow",
    response_model=RunAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def step(
    run_id: str,
    body: DebugStep,
    service: Debug,
    queue: Dispatch,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    result = await service.step(run_id, body, version, key)
    queue.notify()
    return mutation_response(result)


@router.post(
    "/updates",
    operation_id="updateDebugState",
    response_model=DebugState,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def update_state(
    run_id: str, body: DebugUpdate, request: Request, version: ResourceVersion, key: IdempotencyKey
) -> JSONResponse:
    return mutation_response(
        await request.app.state.workflow_state_edits.update(run_id, body, version, key)
    )
