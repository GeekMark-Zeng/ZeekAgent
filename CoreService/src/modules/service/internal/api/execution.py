"""Read durable attempts and invocations independently of event retention."""

from fastapi import APIRouter, Response

from zeekagent.domain.execution import AttemptPage, Invocation, InvocationPage
from zeekagent.modules.service.internal.api.dependencies import Paging
from zeekagent.modules.service.internal.api.runs import Runs
from zeekagent.modules.storage.api.execution_reads import ExecutionReads

router = APIRouter(prefix="/api/v1", tags=["Runs"])


@router.get("/runs/{run_id}/attempts", operation_id="listAttempts")
async def list_attempts(run_id: str, service: Runs, page: Paging) -> AttemptPage:
    value = await ExecutionReads(service.database).page(
        run_id,
        "attempts",
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )
    return AttemptPage.model_validate(value.model_dump())


@router.get("/runs/{run_id}/invocations", operation_id="listInvocations")
async def list_invocations(run_id: str, service: Runs, page: Paging) -> InvocationPage:
    value = await ExecutionReads(service.database).page(
        run_id,
        "invocations",
        limit=page.limit,
        cursor=page.cursor,
        snapshot_cursor=page.snapshot_cursor,
    )
    return InvocationPage.model_validate(value.model_dump())


@router.get("/invocations/{invocation_id}", operation_id="getInvocation")
async def get_invocation(invocation_id: str, service: Runs, response: Response) -> Invocation:
    value = await ExecutionReads(service.database).invocation(invocation_id)
    response.headers["ETag"] = f'"{value.version}"'
    return value
