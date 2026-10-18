"""Idempotent task admission, versioned transitions, and durable event cursors."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.persistence.agent_task_tables import (
    agent_task_events,
    agent_tasks,
)
from zeekagent.persistence.transactions import Database

TaskMutation = Callable[[AsyncConnection, AgentTask], Awaitable[None]]


def matched_task(value: Any, contract: AgentTaskContract) -> AgentTask:
    task = AgentTask.model_validate(value)
    digest = task.admission_digest or content_digest(task.contract.model_dump(mode="json"))
    if digest != content_digest(contract.model_dump(mode="json")):
        raise ServiceError(
            ErrorCode.IDEMPOTENCY_CONFLICT,
            "The task call was replayed with a different contract.",
            409,
        )
    return task


class AgentTaskRepository:
    def __init__(self, database: Database, development_id: str) -> None:
        self.database, self.development_id = database, development_id

    async def find(
        self,
        logical_key: str,
        contract: AgentTaskContract,
        run_id: str,
    ) -> AgentTask | None:
        async with self.database.engine.connect() as connection:
            existing = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.development_id == self.development_id,
                    agent_tasks.c.run_id == run_id,
                    agent_tasks.c.logical_key == logical_key,
                )
            )
        return matched_task(existing, contract) if existing is not None else None

    async def get(self, identifier: str) -> AgentTask:
        async with self.database.engine.connect() as connection:
            return await self._get(connection, identifier)

    async def _get(self, connection: AsyncConnection, identifier: str) -> AgentTask:
        value = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(
                agent_tasks.c.id == identifier,
                agent_tasks.c.development_id == self.development_id,
            )
        )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Agent task not found.", 404)
        return AgentTask.model_validate(value)

    async def list(self) -> list[AgentTask]:
        created = (
            select(
                agent_task_events.c.task_id,
                func.min(agent_task_events.c.sequence).label("creation_sequence"),
            )
            .where(agent_task_events.c.development_id == self.development_id)
            .group_by(agent_task_events.c.task_id)
            .subquery()
        )
        async with self.database.engine.connect() as connection:
            values = await connection.scalars(
                select(agent_tasks.c.snapshot_json)
                .outerjoin(created, agent_tasks.c.id == created.c.task_id)
                .where(agent_tasks.c.development_id == self.development_id)
                .order_by(created.c.creation_sequence, agent_tasks.c.id)
            )
            return [AgentTask.model_validate(value) for value in values]

    async def create(
        self,
        logical_key: str,
        contract: AgentTaskContract,
        run_id: str,
        generation: int,
        *,
        admit: TaskMutation | None = None,
        baseline_snapshot_id: str | None = None,
        managed_by: Literal["coordinator", "verification"] = "coordinator",
        execution_binding: dict[str, Any] | None = None,
        command_check: dict[str, Any] | None = None,
    ) -> AgentTask:
        async with self.database.transaction() as transaction:
            connection = transaction.connection
            existing = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.development_id == self.development_id,
                    agent_tasks.c.run_id == run_id,
                    agent_tasks.c.logical_key == logical_key,
                )
            )
            if existing is not None:
                task = matched_task(existing, contract)
                if task.managed_by != managed_by or task.command_check != command_check:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "A task retry cannot change its acceptance authority.",
                        409,
                    )
                return task
            for identifier in contract.depends_on:
                await self._get(connection, identifier)
            task = AgentTask(
                id=new_id("agent_task"),
                development_id=self.development_id,
                run_id=run_id,
                generation=generation,
                logical_key=logical_key,
                managed_by=managed_by,
                contract=contract,
                admission_digest=content_digest(contract.model_dump(mode="json")),
                baseline_snapshot_id=baseline_snapshot_id,
                command_check=command_check,
            )
            if execution_binding is not None:
                from zeekagent.domain.task_execution import TaskExecutionBinding

                task.execution_binding = (
                    TaskExecutionBinding.model_validate(execution_binding)
                    .for_task(task.id)
                    .model_dump(mode="json")
                )
            if admit is not None:
                await admit(connection, task)
            await connection.execute(
                insert(agent_tasks).values(
                    id=task.id,
                    development_id=self.development_id,
                    run_id=run_id,
                    logical_key=logical_key,
                    revision=task.revision,
                    snapshot_json=task.model_dump(mode="json"),
                )
            )
            await self._event(connection, task)
            return task

    async def change(
        self,
        identifier: str,
        revision: int,
        *,
        mutation: TaskMutation | None = None,
        **values: Any,
    ) -> AgentTask:
        async with self.database.transaction() as transaction:
            connection = transaction.connection
            previous = await self._get(connection, identifier)
            if previous.revision != revision:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The task changed; read its current revision before replying.",
                    409,
                )
            task = AgentTask.model_validate(
                {
                    **previous.model_dump(),
                    **values,
                    "revision": revision + 1,
                }
            )
            if task.contract != previous.contract and task.execution_binding is not None:
                from zeekagent.domain.task_execution import TaskExecutionBinding

                binding = TaskExecutionBinding.model_validate(task.execution_binding)
                if (task.contract.purpose, task.contract.template_ref) != (
                    previous.contract.purpose,
                    previous.contract.template_ref,
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "A resumed task cannot change its purpose or source.",
                        403,
                    )
                task.execution_binding = TaskExecutionBinding.seal(
                    {
                        **binding.model_dump(exclude={"digest"}),
                        "contract_digest": content_digest(task.contract.model_dump(mode="json")),
                    }
                ).model_dump(mode="json")
            if mutation is not None:
                await mutation(connection, task)
            await connection.execute(
                update(agent_tasks)
                .where(agent_tasks.c.id == identifier, agent_tasks.c.revision == revision)
                .values(revision=task.revision, snapshot_json=task.model_dump(mode="json"))
            )
            await self._event(connection, task)
            return task

    async def _event(self, connection: AsyncConnection, task: AgentTask) -> None:
        await connection.execute(
            insert(agent_task_events).values(
                development_id=self.development_id,
                task_id=task.id,
                payload_json={
                    "task_id": task.id,
                    "status": task.status,
                    "revision": task.revision,
                    "summary": str(task.result.get("summary", ""))[:16000],
                    "message": task.message[:8192],
                    "run_id": task.run_id,
                    "generation": task.generation,
                    "execution_epoch": task.execution_epoch,
                },
            )
        )

    async def invalidate_dependencies(
        self,
        connection: AsyncConnection,
        identifiers: Sequence[str],
        upstream: str,
    ) -> None:
        """Invalidate accepted evidence atomically with the upstream assignment revision."""
        for identifier in identifiers:
            current = await self._get(connection, identifier)
            if current.status not in {"accepted", "succeeded"}:
                continue
            task = current.model_copy(
                update={
                    "status": "blocked",
                    "revision": current.revision + 1,
                    "result": {
                        "summary": "An accepted dependency is being revised; "
                        "resume the original task after reaccepting " + upstream + "."
                    },
                }
            )
            await connection.execute(
                update(agent_tasks)
                .where(agent_tasks.c.id == identifier)
                .values(revision=task.revision, snapshot_json=task.model_dump(mode="json"))
            )
            await self._event(connection, task)

    async def events(
        self, after: int, *, actionable: bool = False, limit: int = 256
    ) -> dict[str, Any]:
        async with self.database.engine.connect() as connection:
            query = select(agent_task_events).where(
                agent_task_events.c.development_id == self.development_id,
                agent_task_events.c.sequence > after,
            )
            if actionable:
                query = query.where(
                    agent_task_events.c.payload_json["status"]
                    .as_string()
                    .in_(["blocked", "succeeded", "failed", "cancelled", "unknown"])
                )
            rows = (
                (
                    await connection.execute(
                        query.order_by(agent_task_events.c.sequence).limit(limit)
                    )
                )
                .mappings()
                .all()
            )
            cursor = (
                int(rows[-1]["sequence"])
                if rows
                else int(
                    await connection.scalar(
                        select(func.coalesce(func.max(agent_task_events.c.sequence), after)).where(
                            agent_task_events.c.development_id == self.development_id
                        )
                    )
                    or after
                )
            )
        return {
            "cursor": max(after, cursor),
            "events": [{**row["payload_json"], "cursor": row["sequence"]} for row in rows],
        }

    async def takeover_settled(
        self, connection: AsyncConnection, tasks: Sequence[AgentTask]
    ) -> None:
        """Record a mode transition in the caller's atomic ownership transaction."""
        accepted = {"accepted", "succeeded", "blocked", "failed", "cancelled"}
        for previous in tasks:
            current = await self._get(connection, previous.id)
            if current.revision != previous.revision:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The assignment changed during mode transition.",
                    409,
                )
            if current.status not in accepted and not (
                current.status == "queued" and current.invocation_id is None
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Settle and reconcile assignments before changing their ownership.",
                    409,
                    details={"recovery_required": True},
                )
            if current.result.get("main_takeover"):
                continue
            task = current.model_copy(
                update={
                    "status": "cancelled",
                    "revision": current.revision + 1,
                    "result": {
                        **current.result,
                        "main_takeover": True,
                        "takeover_reason": "deepbuild_mode_transition",
                        "previous_status": current.status,
                    },
                }
            )
            await connection.execute(
                update(agent_tasks)
                .where(
                    agent_tasks.c.id == task.id,
                    agent_tasks.c.revision == current.revision,
                )
                .values(revision=task.revision, snapshot_json=task.model_dump(mode="json"))
            )
            await self._event(connection, task)

    async def temporary_execution(
        self,
        connection: AsyncConnection,
        tasks: Sequence[AgentTask],
        *,
        enabled: bool,
        baseline_snapshot_id: str | None = None,
    ) -> None:
        """Preserve task identity and history while the primary agent temporarily implements it."""
        for previous in tasks:
            current = await self._get(connection, previous.id)
            if current.revision != previous.revision:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The assignment changed during temporary execution transfer.",
                    409,
                )
            if current.result.get("main_takeover"):
                continue
            if bool(current.result.get("temporary_main")) == enabled:
                continue
            if current.status not in {
                "accepted",
                "succeeded",
                "blocked",
                "failed",
                "cancelled",
            } and not (current.status == "queued" and current.invocation_id is None):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Settle and reconcile assignments before changing execution.",
                    409,
                )
            result = {**current.result}
            if enabled:
                result.update(temporary_main=True, previous_status=current.status)
            else:
                result.pop("temporary_main", None)
                result["resumed_after_primary_execution"] = True
                result["evidence_invalidated"] = True
            task = current.model_copy(
                update={
                    "status": "blocked",
                    "revision": current.revision + 1,
                    "result": result,
                    "baseline_snapshot_id": baseline_snapshot_id or current.baseline_snapshot_id,
                    "message": current.message
                    if enabled
                    else "Continue your original assignment using the latest task baseline. "
                    "Preserve "
                    "changes made by the primary agent and later completed developments. "
                    "Previous validation evidence must be checked against the current source.",
                }
            )
            await connection.execute(
                update(agent_tasks)
                .where(agent_tasks.c.id == task.id, agent_tasks.c.revision == current.revision)
                .values(revision=task.revision, snapshot_json=task.model_dump(mode="json"))
            )
            await self._event(connection, task)
