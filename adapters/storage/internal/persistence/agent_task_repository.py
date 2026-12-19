"""Idempotent task admission, versioned transitions, and durable event cursors."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from itertools import batched
from typing import Any, Literal

from sqlalchemy import and_, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.agent_task_tables import (
    agent_task_events,
    agent_tasks,
    executing_run_id,
)
from zeekagent.adapters.storage.internal.persistence.task_schedule import TaskSchedule
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract, TaskStatus
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest, new_id
from zeekagent.ports.api.run_lifecycle import TaskHeader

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


async def task_route(database: Database, identifier: str) -> tuple[str, str] | None:
    async with database.engine.connect() as connection:
        row = (
            await connection.execute(
                select(executing_run_id, agent_tasks.c.development_id).where(
                    agent_tasks.c.id == identifier
                )
            )
        ).one_or_none()
    return (row[0], row[1]) if row is not None else None


class DispatchDeferred(Exception):
    """The queue plan or dispatch permission changed before the worker could start."""


class AgentTaskRepository:
    def __init__(
        self, database: Database, development_id: str, *, parent_id: str | None = None
    ) -> None:
        self.parent_id = parent_id
        self._schedule = TaskSchedule()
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

    def _scope(self) -> list[ColumnElement[bool]]:
        scope = [agent_tasks.c.development_id == self.development_id]
        if self.parent_id is not None:
            scope.append(
                agent_tasks.c.snapshot_json["execution_binding"]["parent_invocation_id"].as_string()
                == self.parent_id
            )
        return scope

    async def schedule(self) -> tuple[TaskHeader, ...]:
        async with self.database.engine.connect() as connection:
            return await self._schedule.read(connection, self.development_id, self._scope())

    async def selected(self, identifiers: Sequence[str]) -> list[AgentTask]:
        if not identifiers:
            return []
        tasks = {}
        async with self.database.engine.connect() as connection:
            for batch in batched(identifiers, 512):
                rows = await connection.scalars(
                    select(agent_tasks.c.snapshot_json).where(
                        *self._scope(), agent_tasks.c.id.in_(batch)
                    )
                )
                for value in rows:
                    task = AgentTask.model_validate(value)
                    tasks[task.id] = task
        return [tasks[identifier] for identifier in identifiers if identifier in tasks]

    async def list(self, *, statuses: tuple[TaskStatus, ...] | None = None) -> list[AgentTask]:
        if statuses is not None:
            plan = await self.schedule()
            selected = await self.selected([task.id for task in plan if task.status in statuses])
            return [task for task in selected if task.status in statuses]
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
                .where(*self._scope())
                .order_by(created.c.creation_sequence, agent_tasks.c.id)
            )
            return [AgentTask.model_validate(value) for value in values]

    async def status_page(
        self, *, after_cursor: int = 0, include_completed: bool = False, limit: int = 32
    ) -> dict[str, Any]:
        latest = (
            select(
                agent_task_events.c.task_id, func.max(agent_task_events.c.sequence).label("cursor")
            )
            .where(agent_task_events.c.development_id == self.development_id)
            .group_by(agent_task_events.c.task_id)
            .subquery()
        )
        scope = self._scope()
        query = select(agent_tasks.c.snapshot_json, latest.c.cursor).join(
            latest, latest.c.task_id == agent_tasks.c.id
        )
        async with self.database.engine.connect() as connection:
            watermark = (
                await connection.scalar(
                    select(func.max(latest.c.cursor))
                    .select_from(agent_tasks)
                    .join(latest, latest.c.task_id == agent_tasks.c.id)
                    .where(*scope)
                )
                or 0
            )
            scope.extend([latest.c.cursor > after_cursor, latest.c.cursor <= watermark])
            if not include_completed and after_cursor == 0:
                state = agent_tasks.c.snapshot_json
                scope.append(
                    or_(
                        state["status"]
                        .as_string()
                        .in_(["queued", "running", "blocked", "cancelling", "unknown"]),
                        and_(
                            func.coalesce(state["managed_by"].as_string(), "coordinator")
                            == "coordinator",
                            state["status"].as_string() != "accepted",
                            func.coalesce(
                                state["result"]["steering_retired"].as_boolean(), False
                            ).is_(False),
                        ),
                    )
                )
            rows = list(
                await connection.execute(
                    query.where(*scope).order_by(latest.c.cursor).limit(limit + 1)
                )
            )
        more = len(rows) > limit
        selected = rows[:limit]
        return {
            "tasks": [AgentTask.model_validate(row.snapshot_json) for row in selected],
            "cursor": selected[-1].cursor if more else max(after_cursor, watermark),
            "has_more": more,
        }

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
            from zeekagent.adapters.storage.internal.persistence.verification_policy import (
                require_review_admission,
            )

            policy = await require_review_admission(connection, task)
            if policy is not None:
                task.verification_strategy = policy.strategy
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

    async def begin_execution(
        self,
        task: AgentTask,
        run_id: str,
        generation: int,
        mutation: TaskMutation | None,
        *,
        permitted: Callable[[], bool],
    ) -> AgentTask | None:
        """Recheck prerequisites after acquiring a lease and before changing the task epoch."""

        async def admit(connection: AsyncConnection, candidate: AgentTask) -> None:
            dependencies = set(candidate.contract.depends_on)
            if dependencies:
                accepted = await connection.scalars(
                    select(agent_tasks.c.id).where(
                        *self._scope(),
                        agent_tasks.c.id.in_(dependencies),
                        agent_tasks.c.snapshot_json["status"].as_string() == "accepted",
                    )
                )
                if dependencies != set(accepted):
                    raise DispatchDeferred
            if mutation is not None:
                await mutation(connection, candidate)
            if not permitted():
                raise DispatchDeferred

        if task.status != "queued" or not permitted():
            return None
        try:
            return await self.change(
                task.id,
                task.revision,
                status="running",
                execution_epoch=task.execution_epoch + 1,
                run_id=run_id,
                generation=generation,
                mutation=admit,
            )
        except DispatchDeferred:
            return None
        except ServiceError as error:
            if error.code == ErrorCode.VERSION_CONFLICT:
                current = await self.get(task.id)
                if current.revision != task.revision:
                    return None
            raise

    async def change(
        self,
        identifier: str,
        revision: int,
        *,
        mutation: TaskMutation | None = None,
        guidance_revision: int | None = None,
        retired: bool | None = None,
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
            # Worker results cannot grant their own steering admission or retire themselves.
            result = dict(values.get("result", previous.result))
            for key in ("steering_revision", "steering_retired"):
                result.pop(key, None)
                if key in previous.result:
                    result[key] = previous.result[key]
            if guidance_revision:
                result["steering_revision"] = max(previous.guidance_revision, guidance_revision)
            if retired is not None:
                result["steering_retired"] = retired
            values["result"] = result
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
            from zeekagent.adapters.storage.internal.persistence.verification_policy import (
                require_review_admission,
                review_cost,
            )

            if review_cost(task) > review_cost(previous) or (
                task.execution_epoch > previous.execution_epoch and review_cost(task)
            ):
                await require_review_admission(connection, task, previous=previous)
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
                    **(
                        {"user_output": task.result["user_output"]}
                        if task.status in {"succeeded", "accepted"} and "user_output" in task.result
                        else {}
                    ),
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
        self,
        after: int,
        *,
        actionable: bool = False,
        limit: int = 256,
        run_id: str | None = None,
        generation: int | None = None,
    ) -> dict[str, Any]:
        e = agent_task_events.c
        scope = [e.development_id == self.development_id, e.sequence > after]
        if self.parent_id is not None:
            scope.append(e.task_id.in_(select(agent_tasks.c.id).where(*self._scope())))
        if run_id is not None:
            scope.append(e.payload_json["run_id"].as_string() == run_id)
        if generation is not None:
            scope.append(e.payload_json["generation"].as_integer() == generation)
        async with self.database.engine.connect() as connection:
            # Bound the read before checking for actionable rows. A later commit belongs to
            # the next page even if there were no visible events on this one.
            watermark = await connection.scalar(select(func.max(e.sequence)).where(*scope))
            if watermark is None:
                return {"cursor": after, "events": []}
            scope.append(e.sequence <= watermark)
            if actionable:
                scope.append(
                    e.payload_json["status"]
                    .as_string()
                    .in_(["blocked", "succeeded", "failed", "cancelled", "unknown"])
                )
            rows = (
                await connection.execute(
                    select(e.payload_json, e.sequence)
                    .where(*scope)
                    .order_by(e.sequence)
                    .limit(limit)
                )
            ).all()
        return {
            "cursor": rows[-1].sequence if rows else watermark,
            "events": [{**row.payload_json, "cursor": row.sequence} for row in rows],
        }
