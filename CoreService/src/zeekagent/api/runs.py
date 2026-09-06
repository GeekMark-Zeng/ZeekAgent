"""Read persistent main-run resources and their stable lists."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from zeekagent.api.dependencies import Paging
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_snapshots import RunSnapshotService
from zeekagent.application.runs import RunService
from zeekagent.domain.runs import Run, RunInputPage, RunPage, RunQuestionPage, RunSnapshot

router = APIRouter(prefix="/api/v1", tags=["Runs"])


def run_service(request: Request) -> RunService:
    service: RunService = request.app.state.runs
    return service


Runs = Annotated[RunService, Depends(run_service)]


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
