"""Admit, control, and read durable runs independently of client connections."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import CheckpointService
from zeekagent.adapters.engines.langgraph.agent.api.delivery_line_stats import enrich_run
from zeekagent.adapters.engines.langgraph.agent.api.replays import ReplayService
from zeekagent.adapters.engines.langgraph.agent.api.run_collections import RunCollectionService
from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.agent.api.run_retries import RunRetryService
from zeekagent.adapters.engines.langgraph.agent.api.run_snapshots import RunSnapshotService
from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.engines.langgraph.execution.api.output_rates import OutputRateService
from zeekagent.adapters.engines.langgraph.execution.api.run_inputs import RunInputService
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.run_metrics import run_metrics
from zeekagent.domain.checkpoints import CheckpointDetails, CheckpointPage, CheckpointSection
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.output_rates import OutputRate
from zeekagent.domain.replays import PreparedReplayRequest, ResumePreview, ResumePreviewCreate
from zeekagent.domain.run_metrics import RunMetrics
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
    TurnRetry,
)
from zeekagent.service.internal.api.dependencies import (
    IDEMPOTENT,
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    Paging,
    ResourceVersion,
    checkpoint_store,
    mutation_response,
)
from zeekagent.service.internal.runtime.dispatcher import RunDispatcher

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
Checkpoints = Annotated[CheckpointService, Depends(checkpoint_store)]


@router.get("/runs/{run_id}/output-rate", operation_id="getRunOutputRate")
async def get_output_rate(
    run_id: str, service: Runs, response: Response, invocation_id: str | None = None
) -> OutputRate:
    response.headers["Cache-Control"] = "no-store"
    return await OutputRateService(service.database).get(run_id, invocation_id)


@router.post(
    "/turns/{turn_id}/runs",
    operation_id="retryTurn",
    response_model=RunAccepted,
    status_code=202,
    openapi_extra=IDEMPOTENT,
)
async def retry_turn(
    turn_id: str,
    body: TurnRetry,
    service: Runs,
    request: Request,
    queue: Dispatch,
    key: IdempotencyKey,
) -> JSONResponse:
    result = await RunRetryService(service, request.app.state.workflow_runs).retry(
        turn_id, body, key
    )
    queue.notify()
    return mutation_response(result)


@router.get("/sessions/{session_id}/checkpoints", operation_id="listCheckpoints")
async def list_checkpoints(
    session_id: str, checkpoints: Checkpoints, page: Paging
) -> CheckpointPage:
    return await checkpoints.page(
        session_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )


@router.get(
    "/sessions/{session_id}/checkpoints/{checkpoint_id}",
    operation_id="getCheckpointDetails",
    summary="Read saved checkpoint details",
)
async def get_checkpoint_details(
    session_id: str,
    checkpoint_id: str,
    run_id: str,
    section: CheckpointSection,
    service: Runs,
    checkpoints: Checkpoints,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> CheckpointDetails:
    run = await service.get(run_id)
    if run.session_id != session_id:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "Checkpoint not found in this session.", 404
        )
    response.headers["Cache-Control"] = "no-store"
    return await checkpoints.details(run, checkpoint_id, section, offset, limit)


@router.post(
    "/runs/{run_id}/resume-previews",
    operation_id="previewResume",
    response_model=ResumePreview,
    status_code=201,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def preview_replay(
    run_id: str,
    body: ResumePreviewCreate,
    service: Runs,
    request: Request,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    saver = request.app.state.connections.saver
    if saver is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The checkpoint store is unavailable.", 503
        )
    return mutation_response(
        await ReplayService(
            service, CheckpointService(service.database, saver), request.app.state.working_copies
        ).preview(run_id, PreparedReplayRequest(expected_version=version, **body.model_dump()), key)
    )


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
    if body.action == "replay":
        result = await ReplayService(
            service, CheckpointService(service.database, saver), request.app.state.working_copies
        ).resume(run_id, body, version, key)
    else:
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
async def get_run(run_id: str, service: Runs, response: Response, request: Request) -> Run:
    run = await service.get(run_id)
    if (
        service.database.startup_recovery
        and service.database.startup_recovery.remaining
        and request.app.state.dispatcher
    ):
        request.app.state.dispatcher.recovery.prioritize(run_id)
    response.headers["ETag"] = f'"{run.version}"'
    return await enrich_run(ArtifactService(service.database, service.settings), run)


@router.get("/runs/{run_id}/metrics", operation_id="getRunMetrics")
async def get_run_metrics(run_id: str, service: Runs, response: Response) -> RunMetrics:
    response.headers["Cache-Control"] = "no-store"
    return await run_metrics(service.database, run_id)


@router.get("/turns/{turn_id}/runs", operation_id="listTurnRuns")
async def list_turn_runs(turn_id: str, service: Runs, page: Paging) -> RunPage:
    result = await service.list_turn_runs(
        turn_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
    output = RunPage.model_validate(result.model_dump())
    artifacts = ArtifactService(service.database, service.settings)
    output.items = [await enrich_run(artifacts, run) for run in output.items]
    return output


@router.get("/sessions/{session_id}/runs", operation_id="listSessionRuns")
async def list_session_runs(session_id: str, service: Runs, page: Paging) -> RunPage:
    result = await service.list_session_runs(
        session_id, limit=page.limit, cursor=page.cursor, snapshot_cursor=page.snapshot_cursor
    )
    output = RunPage.model_validate(result.model_dump())
    artifacts = ArtifactService(service.database, service.settings)
    output.items = [await enrich_run(artifacts, run) for run in output.items]
    return output


@router.get("/runs/{run_id}/snapshot", operation_id="getRunSnapshot")
async def get_run_snapshot(run_id: str, service: Runs) -> RunSnapshot:
    snapshot = await RunSnapshotService(service.database).capture(run_id)
    snapshot.run = await enrich_run(
        ArtifactService(service.database, service.settings), snapshot.run
    )
    return snapshot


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
