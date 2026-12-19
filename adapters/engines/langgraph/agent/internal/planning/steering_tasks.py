"""Fence outdated assignments without discarding files, receipts, or original ownership."""

from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.adapters.storage.api.task_constraints import read_scope, scope_id
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.task_constraints import TaskConstraintState

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def stale_assignment(scope: TaskConstraintState | None, task: AgentTask) -> bool:
    return scope is not None and scope.steering_tasks.get(task.id, 0) > task.guidance_revision


async def require_current_assignment(connection: AsyncConnection, task: AgentTask) -> None:
    scope = await read_scope(connection, task.development_id)
    if scope is not None and scope.pending:
        from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary

        # A new input is not yet a rejected contract. Yield to its native boundary
        # before accepting results or publishing effects under the old assignment.
        raise SteeringBoundary()
    if scope is not None and stale_assignment(scope, task):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "User guidance changed this assignment. Settle its effects, then resume with an "
            "updated task and acceptance criteria, or retire it. Existing files remain saved.",
            409,
            details={
                "reason": "steering_assignment_outdated",
                "task_id": task.id,
                "progress_retained": True,
            },
        )


async def assignment_current(tools: "FileToolMiddleware", task: AgentTask) -> bool:
    async with tools.journal.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(tools.run))
    return scope is None or not scope.pending and not stale_assignment(scope, task)


async def child_assignment(tools: "FileToolMiddleware") -> AgentTask | None:
    identifier = tools.configuration.delegation_task_id
    if identifier is None or tools.run.development_id is None:
        return None
    return await AgentTaskRepository(tools.journal.database, tools.run.development_id).get(
        identifier
    )


async def acceptance_revision(tools: "FileToolMiddleware") -> int:
    async with tools.journal.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(tools.run))
    return (
        scope.acceptance_revision
        if (
            scope is not None
            and scope.steering is not None
            and scope.steering.run_id == tools.run.id
        )
        else 0
    )
