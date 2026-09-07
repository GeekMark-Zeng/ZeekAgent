"""Admit, control, and read durable runs independently of client connections."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.api.dependencies import (
    IDEMPOTENT,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    mutation_response,
)
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.application.run_snapshots import RunSnapshotService
from zeekagent.application.runs import RunService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import (
    Run,
    RunAccepted,
    RunCancel,
    RunInput,
    RunInputCreate,
    RunInputPage,
    RunPage,
    RunQuestionPage,
    RunSnapshot,
    TurnCreate,
)
from zeekagent.runtime.dispatcher import RunDispatcher

router = APIRouter(prefix="/api/v1", tags=["Runs"])


def run_service(request: Request) -> RunService:
    service: RunService = request.app.state.runs
    return service


Runs = Annotated[RunService, Depends(run_service)]


def dispatcher(request: Request) -> RunDispatcher:
    service: RunDispatcher | None = request.app.state.dispatcher
    if service is None or service.stopping:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The run executor is not started.", 503
        )
    return service


Dispatch = Annotated[RunDispatcher, Depends(dispatcher)]


@router.post(
    "/sessions/{session_id}/turns",
    operation_id="createTurn",
    response_model=RunAccepted,
    status_code=202,
    openapi_extra=IDEMPOTENT,
)
async def create_turn(
    session_id: str, body: TurnCreate, service: Runs, queue: Dispatch, key: IdempotencyKey
) -> JSONResponse:
    result = await service.create_turn(session_id, body, key)
    queue.notify()
    return mutation_response(result)


@router.post(
    "/runs/{run_id}/cancel",
    operation_id="cancelRun",
    response_model=RunAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def cancel_run(
    run_id: str,
    body: RunCancel,
    service: Runs,
    queue: Dispatch,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    result = await service.cancel(run_id, body, version, key)
    queue.notify()
    return mutation_response(result)


@router.post(
    "/runs/{run_id}/resume",
    operation_id="resumeRun",
    response_model=RunAccepted,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def resume_run(
    run_id: str,
    body: RunResume,
    request: Request,
    service: Runs,
    queue: Dispatch,
    version: ResourceVersion,
    key: IdempotencyKey,
) -> JSONResponse:
    saver = request.app.state.connections.saver
    if saver is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The checkpoint store is unavailable.", 503
        )
    result = await RunContinuationService(service, saver).resume(run_id, body, version, key)
    queue.notify()
    return mutation_response(result)


@router.post(
    "/runs/{run_id}/inputs",
    operation_id="submitRunInput",
    response_model=RunInput,
    status_code=202,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def submit_run_input(
    run_id: str,
    body: RunInputCreate,
    service: Runs,
    queue: Dispatch,
    version: ResourceVersion,
    key: IdempotencyKey,
    request: Request,
) -> JSONResponse:
    result = await RunInputService(service.database).submit(run_id, body, version, key)
    saver = request.app.state.connections.saver
    if body.kind == "answer" and saver is not None:
        await RunContinuationService(service, saver).queue_answered(run_id)
    queue.notify()
    return mutation_response(result)


@router.get("/runs/{run_id}", operation_id="getRun")
async def get_run(run_id: str, service: Runs, response: Response) -> Run:
    run = await service.get(run_id)
    response.headers["ETag"] = f'"{run.version}"'
    return run


@router.get("/turns/{turn_id}/runs", operation_id="listTurnRuns")
async def list_turn_runs(turn_id: str, service: Runs, page: Paging) -> RunPage:
    result = await service.list_turn_runs(
        turn_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
    return RunPage.model_validate(result.model_dump())


@router.get("/runs/{run_id}/snapshot", operation_id="getRunSnapshot")
async def get_run_snapshot(run_id: str, service: Runs) -> RunSnapshot:
    return await RunSnapshotService(service.database).capture(run_id)


@router.get("/runs/{run_id}/inputs", operation_id="listRunInputs")
async def list_run_inputs(run_id: str, service: Runs, page: Paging) -> RunInputPage:
    result = await RunCollectionService(service.database).page(
        run_id,
        "inputs",
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )
    return RunInputPage.model_validate(result.model_dump())


@router.get("/runs/{run_id}/questions", operation_id="listRunQuestions")
async def list_run_questions(run_id: str, service: Runs, page: Paging) -> RunQuestionPage:
    result = await RunCollectionService(service.database).page(
        run_id,
        "questions",
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )
    return RunQuestionPage.model_validate(result.model_dump())
