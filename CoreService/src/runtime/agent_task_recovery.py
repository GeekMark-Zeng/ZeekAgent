"""Reconcile retained child checkpoints and receipts before allowing a replacement worker."""

from typing import TYPE_CHECKING

from sqlalchemy import select

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.persistence.execution_repository import get_invocation
from zeekagent.persistence.operation_tables import operations
from zeekagent.runtime.delegation_results import delegate_result

if TYPE_CHECKING:
    from zeekagent.runtime.agent_task_tools import AgentTaskTools


async def reconcile_task(tools: "AgentTaskTools", task: AgentTask) -> AgentTask:
    repository = tools.repository
    database = repository.database
    if (task.run_id, task.generation) != (tools.parent.run.id, tools.parent.run.generation):
        return await repository.change(
            task.id,
            task.revision,
            status="unknown",
            result={
                "summary": "An earlier execution must be handed off before resuming its child."
            },
        )
    async with database.engine.connect() as connection:
        uncertain = (
            await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["invocation_id"].as_string() == task.invocation_id,
                    operations.c.status.in_(["running", "unknown"]),
                )
                .limit(1)
            )
            if task.invocation_id
            else None
        )
        invocation = (
            await get_invocation(connection, task.invocation_id) if task.invocation_id else None
        )
    if uncertain is not None:
        return await repository.change(
            task.id,
            task.revision,
            status="unknown",
            result={
                "summary": "Reconcile the interrupted task's effect before resuming.",
                "operation_id": uncertain,
            },
        )
    if task.status == "cancelling":
        return await repository.change(task.id, task.revision, status="cancelled")
    if invocation is not None and invocation.status == "succeeded":
        return await repository.change(
            task.id,
            task.revision,
            status="succeeded",
            result=delegate_result(invocation, tools.parent.run.session_id),
        )
    saver = tools.delegation.driver.connections.saver
    saved = (
        await saver.aget_tuple({"configurable": {"thread_id": "agent-task:" + task.id}})
        if saver is not None and invocation is not None
        else None
    )
    if invocation is not None and (
        saved is None
        or saved.checkpoint.get("channel_values", {}).get("zeek_invocation_id") != invocation.id
    ):
        return await repository.change(
            task.id,
            task.revision,
            status="unknown",
            result={"summary": "The interrupted task has no verified retained checkpoint."},
        )
    if saved is not None and not saved.checkpoint.get("channel_values", {}).get("messages"):
        return await repository.change(
            task.id,
            task.revision,
            status="unknown",
            result={"summary": "The child checkpoint has no retained execution history."},
        )
    return await repository.change(
        task.id,
        task.revision,
        status="queued",
        result={
            **task.result,
            "restart_reconciled": True,
            "service_shutdown": False,
            "parent_waiting": False,
        },
    )
