"""Read-before-checkpoint delivery with stable message identities and replay-safe admission."""

from typing import Literal

from sqlalchemy import func, insert, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox_tables import (
    agent_task_message_receipts as receipts,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox_tables import (
    agent_task_messages as messages,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.agent_tasks import (
    AgentTask,
    AgentTaskMessage,
    AgentTaskMessagePage,
    AgentTaskSummary,
    TaskMessageKind,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.subagent_events import SubagentMessageEventPayload


class AgentTaskMailbox:
    def __init__(self, repository: AgentTaskRepository) -> None:
        self.repository = repository

    async def send(
        self,
        task_id: str,
        logical_key: str,
        content: str,
        *,
        kind: TaskMessageKind = "context",
        sender: Literal["user", "coordinator"] = "coordinator",
        expected_revision: int | None = None,
        expected_generation: int | None = None,
    ) -> AgentTaskMessage:
        async with self.repository.database.transaction() as transaction:
            task = await self.repository._get(transaction.connection, task_id)
            return await self.append(
                transaction.connection,
                task,
                logical_key,
                content,
                kind=kind,
                sender=sender,
                expected_revision=expected_revision,
                expected_generation=expected_generation,
            )

    async def append(
        self,
        connection: AsyncConnection,
        task: AgentTask,
        logical_key: str,
        content: str,
        *,
        kind: TaskMessageKind,
        sender: Literal["user", "coordinator"],
        expected_revision: int | None = None,
        expected_generation: int | None = None,
    ) -> AgentTaskMessage:
        if not content.strip() or len(content) > 32768:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Provide a bounded, nonempty message.")
        existing = (
            (
                await connection.execute(
                    select(messages).where(
                        messages.c.task_id == task.id, messages.c.logical_key == logical_key
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if existing is not None:
            saved = AgentTaskMessage.model_validate(existing["payload_json"])
            if (saved.content, saved.kind, saved.sender) != (content, kind, sender):
                raise ServiceError(
                    ErrorCode.IDEMPOTENCY_CONFLICT,
                    "The message identifier already refers to different content.",
                    409,
                )
            return saved.model_copy(update={"sequence": int(existing["sequence"])})
        if task.status not in {"queued", "running", "blocked"}:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Resume the existing assignment before sending another message.",
                409,
            )
        if expected_revision is not None and task.revision != expected_revision:
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The task revision changed.", 412)
        if expected_generation is not None and task.generation != expected_generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The task generation changed.", 409
            )
        value = AgentTaskMessage(
            id=new_id("task_message"),
            task_id=task.id,
            sequence=0,
            sender=sender,
            kind=kind,
            content=content,
            created_at=utc_now().isoformat(),
        )
        sequence = await connection.scalar(
            insert(messages)
            .values(
                id=value.id,
                task_id=task.id,
                logical_key=logical_key,
                payload_json=value.model_dump(mode="json"),
            )
            .returning(messages.c.sequence)
        )
        assert sequence is not None
        return value.model_copy(update={"sequence": int(sequence)})

    async def poll(self, task_id: str, after: int = 0, limit: int = 100) -> AgentTaskMessagePage:
        if after < 0 or not 1 <= limit <= 200:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "Invalid message page bounds.")
        async with self.repository.database.engine.connect() as connection:
            await self.repository._get(connection, task_id)
            confirmed = (
                await connection.scalar(
                    select(receipts.c.cursor).where(receipts.c.task_id == task_id)
                )
                or 0
            )
            rows = (
                (
                    await connection.execute(
                        select(messages)
                        .where(messages.c.task_id == task_id, messages.c.sequence > after)
                        .order_by(messages.c.sequence)
                        .limit(limit + 1)
                    )
                )
                .mappings()
                .all()
            )
            items = [
                AgentTaskMessage.model_validate(
                    {
                        **row["payload_json"],
                        "sequence": row["sequence"],
                        "delivered": row["sequence"] <= confirmed,
                    }
                )
                for row in rows[:limit]
            ]
        cursor = items[-1].sequence if items else after
        return AgentTaskMessagePage(
            items=items, cursor=cursor, next_cursor=cursor if len(rows) > limit else None
        )

    async def confirm(self, task_id: str, cursor: int, *, publish_event: bool = False) -> None:
        """Call only with a cursor loaded from a durable child graph checkpoint."""
        async with self.repository.database.transaction() as transaction:
            connection = transaction.connection
            task = await self.repository._get(connection, task_id)
            previous = (
                await connection.scalar(
                    select(receipts.c.cursor).where(receipts.c.task_id == task_id)
                )
                or 0
            )
            maximum = (
                await connection.scalar(
                    select(func.max(messages.c.sequence)).where(messages.c.task_id == task_id)
                )
                or 0
            )
            if cursor < 0 or cursor > maximum:
                raise ServiceError(ErrorCode.INVALID_REQUEST, "The message cursor is invalid.")
            await connection.execute(
                sqlite_insert(receipts)
                .values(task_id=task_id, cursor=cursor)
                .on_conflict_do_update(
                    index_elements=[receipts.c.task_id],
                    set_={"cursor": func.max(receipts.c.cursor, cursor)},
                )
            )
            if publish_event and cursor > previous:
                run = (
                    (await connection.execute(select(runs).where(runs.c.id == task.run_id)))
                    .mappings()
                    .one()
                )
                await transaction.append_event(
                    EventDraft(
                        type="subagent.event",
                        session_id=run["session_id"],
                        turn_id=run["turn_id"],
                        run_id=task.run_id,
                        generation=task.generation,
                        invocation_id=task.invocation_id,
                        payload=SubagentMessageEventPayload(
                            action="message_delivered",
                            task_id=task.id,
                            development_id=task.development_id,
                            message_id=None,
                            message_cursor=cursor,
                        ).model_dump(mode="json"),
                    )
                )

    async def pending_tasks(self) -> list[str]:
        async with self.repository.database.engine.connect() as connection:
            return list(
                await connection.scalars(
                    select(messages.c.task_id)
                    .distinct()
                    .join(agent_tasks, agent_tasks.c.id == messages.c.task_id)
                    .outerjoin(receipts, receipts.c.task_id == messages.c.task_id)
                    .where(
                        agent_tasks.c.development_id == self.repository.development_id,
                        messages.c.sequence > func.coalesce(receipts.c.cursor, 0),
                    )
                )
            )

    async def requeue_if_pending(self, connection: AsyncConnection, task: AgentTask) -> None:
        """Finalize success atomically with mail admission, retaining the same task identity."""
        if task.status != "succeeded":
            return
        pending = await connection.scalar(
            select(messages.c.sequence)
            .outerjoin(receipts, receipts.c.task_id == messages.c.task_id)
            .where(
                messages.c.task_id == task.id,
                messages.c.sequence > func.coalesce(receipts.c.cursor, 0),
            )
            .limit(1)
        )
        if pending is not None:
            task.status = "queued"
            task.result = {**task.result, "pending_mail": True}

    async def summaries(self, tasks: list[AgentTask]) -> list[AgentTaskSummary]:
        async with self.repository.database.engine.connect() as connection:
            receipt_rows = await connection.execute(
                select(receipts).where(receipts.c.task_id.in_([task.id for task in tasks]))
            )
            cursors = {row.task_id: row.cursor for row in receipt_rows}
            pending_rows = await connection.execute(
                select(messages.c.task_id, func.count().label("pending_count"))
                .outerjoin(receipts, receipts.c.task_id == messages.c.task_id)
                .where(
                    messages.c.task_id.in_([task.id for task in tasks]),
                    messages.c.sequence > func.coalesce(receipts.c.cursor, 0),
                )
                .group_by(messages.c.task_id)
            )
            pending = {row.task_id: row.pending_count for row in pending_rows}
        return [
            AgentTaskSummary(
                **task.model_dump(),
                pending_message_count=pending.get(task.id, 0),
                message_cursor=cursors.get(task.id, 0),
            )
            for task in tasks
        ]
