"""Inspect and supervise durable child tasks without changing their assignment contracts."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from zeekagent.adapters.engines.langgraph.agent.api.agent_tasks import AgentTaskService
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.agent_tasks import (
    AgentTask,
    AgentTaskCancel,
    AgentTaskMessage,
    AgentTaskMessageCreate,
    AgentTaskMessagePage,
    AgentTaskPage,
)
from zeekagent.service.internal.api.dependencies import (
    VERSIONED_IDEMPOTENT,
    IdempotencyKey,
    ResourceVersion,
    database,
    mutation_response,
)

router = APIRouter(prefix="/api/v1", tags=["Runs"])
Store = Annotated[Database, Depends(database)]


@router.get(
    "/developments/{development_id}/agent-tasks",
    operation_id="listAgentTasks",
    response_model=AgentTaskPage,
)
async def list_tasks(development_id: str, store: Store) -> AgentTaskPage:
    return await AgentTaskService(store).list(development_id)


@router.get(
    "/agent-tasks/{task_id}/messages",
    operation_id="listAgentTaskMessages",
    response_model=AgentTaskMessagePage,
)
async def list_messages(
    task_id: str,
    request: Request,
    store: Store,
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> AgentTaskMessagePage:
    return await AgentTaskService(store).messages(
        task_id, cursor, limit, saver=request.app.state.connections.saver
    )


@router.post(
    "/agent-tasks/{task_id}/messages",
    operation_id="sendAgentTaskMessage",
    response_model=AgentTaskMessage,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def send_message(
    task_id: str,
    body: AgentTaskMessageCreate,
    request: Request,
    store: Store,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    result = await AgentTaskService(store).send(task_id, body, key, version)
    scheduler = getattr(request.app.state, "task_scheduler", None)
    if scheduler is not None:
        await scheduler.notify_task(task_id)
    return mutation_response(result)


@router.post(
    "/agent-tasks/{task_id}/cancel",
    operation_id="cancelAgentTask",
    response_model=AgentTask,
    openapi_extra=VERSIONED_IDEMPOTENT,
)
async def cancel_task(
    task_id: str,
    body: AgentTaskCancel,
    request: Request,
    store: Store,
    key: IdempotencyKey,
    version: ResourceVersion,
) -> JSONResponse:
    result = await AgentTaskService(store).cancel(task_id, body, key, version)
    scheduler = getattr(request.app.state, "task_scheduler", None)
    if scheduler is not None:
        # The durable request is authoritative. The scheduler polls it after restart.
        await scheduler.notify(str(result.body["run_id"]))
    return mutation_response(result)
