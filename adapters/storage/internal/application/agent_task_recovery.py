"""Observe interrupted tasks and settle their state with worker fencing atomically."""

from typing import Any, Literal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.serialization import utc_now


async def _fence_previous_worker(connection: AsyncConnection, task: AgentTask) -> None:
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


class AgentTaskRecoveryRepository:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def interrupted(self) -> list[AgentTask]:
        async with self._database.engine.connect() as connection:
            values = await connection.scalars(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.snapshot_json["status"].as_string().in_(["running", "cancelling"])
                )
            )
            return [AgentTask.model_validate(value) for value in values]

    async def uncertain_operation(self, task: AgentTask) -> str | None:
        async with self._database.engine.connect() as connection:
            return (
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

    async def settle(
        self,
        task: AgentTask,
        status: Literal["unknown", "cancelled", "blocked"],
        result: dict[str, Any],
    ) -> AgentTask:
        return await AgentTaskRepository(self._database, task.development_id).change(
            task.id,
            task.revision,
            status=status,
            mutation=_fence_previous_worker,
            result=result,
        )
