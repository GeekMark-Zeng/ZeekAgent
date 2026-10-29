"""Publish truthful child state after startup without scheduling replacement executions."""

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.storage.api.agent_task_lease_tables import agent_task_leases
from zeekagent.modules.storage.api.agent_task_repository import AgentTaskRepository
from zeekagent.modules.storage.api.agent_task_tables import agent_tasks
from zeekagent.modules.storage.api.operation_tables import operations
from zeekagent.modules.storage.api.transactions import Database


async def reconcile_interrupted_tasks(database: Database) -> None:
    """Run under the service's exclusive startup lock, before any worker can start."""
    async with database.engine.connect() as connection:
        values = list(
            await connection.scalars(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.snapshot_json["status"].as_string().in_(["running", "cancelling"])
                )
            )
        )
    for value in values:
        task = AgentTask.model_validate(value)
        async with database.engine.connect() as connection:
            uncertain = (
                await connection.scalar(
                    select(operations.c.id)
                    .where(
                        operations.c.run_id == task.run_id,
                        operations.c.snapshot_json["invocation_id"].as_string()
                        == task.invocation_id,
                        operations.c.status.in_(["running", "unknown"]),
                    )
                    .limit(1)
                )
                if task.invocation_id
                else None
            )
        status = (
            "unknown" if uncertain else "cancelled" if task.status == "cancelling" else "blocked"
        )
        summary = (
            "Execution was interrupted. Reconcile the recorded effect before continuing."
            if uncertain
            else "Execution was interrupted. Progress is retained for explicit continuation."
        )
        await AgentTaskRepository(database, task.development_id).change(
            task.id,
            task.revision,
            status=status,
            mutation=_fence_previous_worker,
            result={
                **task.result,
                "summary": summary,
                "service_shutdown": True,
                **({"operation_id": uncertain} if uncertain else {}),
            },
        )


async def _fence_previous_worker(connection: AsyncConnection, task: AgentTask) -> None:
    # Worker claims are distinct from historical file ownership and native checkpoints.
    now = utc_now().isoformat()
    await connection.execute(
        update(agent_task_leases)
        .where(agent_task_leases.c.task_id == task.id)
        .values(
            owner=None,
            token=agent_task_leases.c.token + 1,
            expires_at=now,
            updated_at=now,
        )
    )
