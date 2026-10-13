"""User-facing task supervision without granting new assignment or filesystem scope."""

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.agent_tasks import (
    AgentTask,
    AgentTaskCancel,
    AgentTaskMessageCreate,
    AgentTaskMessagePage,
    AgentTaskPage,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import Run
from zeekagent.domain.subagent_events import (
    SubagentMessageEventPayload,
    SubagentTaskEventPayload,
)
from zeekagent.persistence.agent_task_mailbox import AgentTaskMailbox
from zeekagent.persistence.agent_task_repository import AgentTaskRepository
from zeekagent.persistence.agent_task_tables import agent_tasks
from zeekagent.persistence.development_repository import get_development
from zeekagent.persistence.mode_handoff_tables import mode_handoffs
from zeekagent.persistence.resource_scope import require_session
from zeekagent.persistence.run_repository import check_identity, run_record, run_row
from zeekagent.persistence.transactions import Database, MutationResult, Transaction


class AgentTaskService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def _task(self, connection: AsyncConnection, task_id: str) -> AgentTask:
        value = await connection.scalar(
            select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == task_id)
        )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Agent task not found.", 404)
        task = AgentTask.model_validate(value)
        await run_row(connection, task.run_id)
        return task

    async def _admit(
        self,
        connection: AsyncConnection,
        task_id: str,
        version: int,
        generation: int,
    ) -> tuple[AgentTask, Run]:
        task = await self._task(connection, task_id)
        if task.revision != version:
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The task revision changed.", 412)
        if task.generation != generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The task generation changed.", 409
            )
        development = await get_development(connection, task.development_id)
        row = await run_row(connection, task.run_id)
        run = run_record(row)
        check_identity(run, generation=generation)
        if development.active_run_id != run.id or run.status not in {
            "queued",
            "running",
            "waiting_input",
            "waiting_approval",
            "paused",
        }:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The assignment no longer belongs to the active execution.",
                409,
            )
        handoff = await connection.scalar(
            select(mode_handoffs.c.id).where(
                mode_handoffs.c.source_run_id == run.id,
                mode_handoffs.c.status.not_in(["failed", "cancelled", "completed"]),
            )
        )
        if handoff is not None or task.result.get("temporary_main"):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Task control is suspended while execution ownership is transferring.",
                409,
            )
        return task, run

    async def list(self, development_id: str) -> AgentTaskPage:
        async with self.database.engine.connect() as connection:
            development = await get_development(connection, development_id)
            await require_session(connection, development.session_id)
        repository = AgentTaskRepository(self.database, development_id)
        return AgentTaskPage(
            items=await AgentTaskMailbox(repository).summaries(await repository.list())
        )

    async def messages(
        self,
        task_id: str,
        cursor: int = 0,
        limit: int = 100,
        *,
        saver: AsyncSqliteSaver | None = None,
    ) -> AgentTaskMessagePage:
        async with self.database.engine.connect() as connection:
            task = await self._task(connection, task_id)
        mailbox = AgentTaskMailbox(AgentTaskRepository(self.database, task.development_id))
        if saver is not None:
            checkpoint = await saver.aget_tuple(
                {"configurable": {"thread_id": "agent-task:" + task_id}}
            )
            if checkpoint is not None:
                confirmed = checkpoint.checkpoint["channel_values"].get("task_message_cursor", 0)
                if isinstance(confirmed, int) and confirmed > 0:
                    await mailbox.confirm(task_id, confirmed, publish_event=True)
        return await mailbox.poll(task_id, cursor, limit)

    async def send(
        self, task_id: str, request: AgentTaskMessageCreate, key: str, version: int
    ) -> MutationResult:
        if version != request.expected_revision:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "If-Match must match expected_revision.")

        async def mutate(transaction: Transaction) -> MutationResult:
            task, run = await self._admit(
                transaction.connection, task_id, version, request.expected_generation
            )
            mailbox = AgentTaskMailbox(AgentTaskRepository(self.database, task.development_id))
            message = await mailbox.append(
                transaction.connection,
                task,
                "user:" + request.client_message_id,
                request.content,
                kind=request.kind,
                sender="user",
                expected_revision=version,
                expected_generation=request.expected_generation,
            )
            await self._event(
                transaction,
                run,
                task,
                SubagentMessageEventPayload(
                    action="message_queued",
                    task_id=task.id,
                    development_id=task.development_id,
                    message_id=message.id,
                    message_cursor=message.sequence,
                ),
            )
            return MutationResult(
                status_code=200,
                body=message.model_dump(mode="json"),
                headers={"ETag": f'"{task.revision}"'},
            )

        return await self.database.mutate(
            "POST",
            "/agent-tasks/" + task_id + "/messages",
            key,
            request.model_dump(mode="json"),
            mutate,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def cancel(
        self, task_id: str, request: AgentTaskCancel, key: str, version: int
    ) -> MutationResult:
        if version != request.expected_revision:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "If-Match must match expected_revision.")

        async def mutate(transaction: Transaction) -> MutationResult:
            task, run = await self._admit(
                transaction.connection, task_id, version, request.expected_generation
            )
            if task.status in {"unknown", "succeeded", "accepted", "failed"}:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The assignment is completed or needs effect reconciliation.",
                    409,
                )
            if task.status not in {"cancelling", "cancelled"}:
                task = task.model_copy(update={"status": "cancelling", "revision": version + 1})
                await transaction.connection.execute(
                    update(agent_tasks)
                    .where(agent_tasks.c.id == task.id, agent_tasks.c.revision == version)
                    .values(revision=task.revision, snapshot_json=task.model_dump(mode="json"))
                )
                await AgentTaskRepository(self.database, task.development_id)._event(
                    transaction.connection, task
                )
            await self._event(
                transaction,
                run,
                task,
                SubagentTaskEventPayload(
                    action="cancel_requested",
                    task_id=task.id,
                    development_id=task.development_id,
                    status=task.status,
                    revision=task.revision,
                ),
            )
            return MutationResult(
                status_code=200,
                body=task.model_dump(mode="json"),
                headers={"ETag": f'"{task.revision}"'},
            )

        return await self.database.mutate(
            "POST",
            "/agent-tasks/" + task_id + "/cancel",
            key,
            request.model_dump(mode="json"),
            mutate,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def _event(
        self,
        transaction: Transaction,
        run: Run,
        task: AgentTask,
        payload: SubagentTaskEventPayload | SubagentMessageEventPayload,
    ) -> None:
        await transaction.append_event(
            EventDraft(
                type="subagent.event",
                session_id=run.session_id,
                turn_id=run.turn_id,
                run_id=run.id,
                generation=run.generation,
                invocation_id=task.invocation_id,
                payload=payload.model_dump(mode="json"),
            )
        )
