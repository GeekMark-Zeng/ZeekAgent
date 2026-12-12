"""Canonical conversation history with immutable versions and a search projection."""

from itertools import groupby
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import func, insert, select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.resources import (
    ContentBlock,
    Message,
    MessageRole,
    Turn,
    UserInput,
)
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordination import ReceiverPassage
from zeekagent.modules.storage.internal.persistence import conversation_tables as tables
from zeekagent.modules.storage.internal.persistence.execution_repository import (
    execution_event,
    get_attempt,
    get_invocation,
)
from zeekagent.modules.storage.internal.persistence.message_epochs import message_epoch
from zeekagent.modules.storage.internal.persistence.message_pages import MessageSnapshot
from zeekagent.modules.storage.internal.persistence.message_versions import (
    preserve_message_version,
    save_message_version,
)
from zeekagent.modules.storage.internal.persistence.pagination import Paginator
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.run_repository import (
    check_identity,
    run_record,
    run_row,
)
from zeekagent.modules.storage.internal.persistence.search import (
    match_expression,
    search_message_versions,
)
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction


class HistoryService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)

    @staticmethod
    def passage_blocks(passages: tuple[ReceiverPassage, ...]) -> list[ContentBlock]:
        return [
            ContentBlock(
                type="text",
                text=p.text,
                data={
                    "kind": "coordination_source_excerpt",
                    "input_id": p.input_id,
                    "revision": p.revision,
                    "start_offset": p.start,
                    "end_offset": p.end,
                    **({"separate_participants": p.separate_participants} if p.local_text else {}),
                },
            )
            for p in passages
        ]

    @staticmethod
    def input_blocks(input: UserInput) -> list[ContentBlock]:
        blocks = [
            ContentBlock(type="text", text=block.text)
            if block.type == "text"
            else ContentBlock(
                type="image", artifact_id=block.artifact_id, data={"detail": block.detail}
            )
            for block in input.content_blocks
        ]
        if input.selected_skill_ids:
            data = blocks[0].data if isinstance(blocks[0].data, dict) else {}
            blocks[0].data = {**data, "selected_skill_ids": list(input.selected_skill_ids)}
        return blocks

    async def record_turn(
        self,
        transaction: Transaction,
        session_id: str,
        input: UserInput,
        *,
        source_ids: list[str] | None = None,
        passages: tuple[ReceiverPassage, ...] | None = None,
        coordinator: bool = False,
    ) -> Turn:
        session = await require_session(transaction.connection, session_id)
        if session["archived_at"] is not None:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The session is archived.", 403)
        ordinal = 1 + int(
            await transaction.connection.scalar(
                select(func.coalesce(func.max(tables.turns.c.ordinal), 0)).where(
                    tables.turns.c.session_id == session_id
                )
            )
            or 0
        )
        now = utc_now()
        turn = Turn(
            id=new_id("turn"),
            created_at=now,
            updated_at=now,
            session_id=session_id,
            ordinal=ordinal,
            status="queued",
            input=input,
        )
        await transaction.connection.execute(
            insert(tables.turns).values(
                id=turn.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                session_id=session_id,
                ordinal=ordinal,
                status=turn.status,
                input_json=input.model_dump(mode="json"),
            )
        )
        if passages is None:
            await self.record_message(
                transaction,
                session_id,
                "coordinator" if coordinator else "user",
                self.input_blocks(input),
                turn_id=turn.id,
                source_ids=source_ids,
                agent_name="HyperAgent" if coordinator else None,
            )
        else:
            await self.record_excerpts(transaction, session_id, turn.id, passages)
        return turn

    async def record_excerpts(
        self,
        transaction: Transaction,
        session_id: str,
        turn_id: str,
        passages: tuple[ReceiverPassage, ...],
    ) -> list[str]:
        recorded = []
        for origin, group in groupby(passages, key=lambda p: p.input_id):
            message = await self.record_message(
                transaction,
                session_id,
                "user",
                self.passage_blocks(tuple(group)),
                turn_id=turn_id,
                source_ids=[origin],
            )
            recorded.append(message.id)
        return recorded

    async def publish_workflow_output(
        self,
        run: Run,
        invocation_id: str,
        attempt_id: str,
        blocks: list[ContentBlock],
    ) -> None:
        """Publish exactly one answer for the root or nested workflow that produced it."""
        async with self.database.transaction() as transaction:
            connection = transaction.connection
            invocation = await get_invocation(connection, invocation_id)
            attempt = await get_attempt(connection, attempt_id)
            current = run_record(await run_row(connection, run.id))
            check_identity(current, generation=run.generation)
            if (
                current.session_id != run.session_id
                or current.turn_id != run.turn_id
                or invocation.run_id != current.id
                or invocation.generation != current.generation
                or invocation.kind != "workflow"
                or attempt.invocation_id != invocation.id
                or attempt.kind != "graph"
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The workflow output has a different scope.", 409
                )
            messages = tables.messages.c
            existing = await connection.scalar(
                select(messages.id)
                .where(
                    messages.owner_session_id == current.session_id,
                    messages.turn_id == current.turn_id,
                    messages.invocation_id == invocation.id,
                    messages.role == "assistant",
                    messages.agent_name == "workflow",
                )
                .limit(1)
            )
            if existing is not None:
                return
            if (current.status, invocation.status, attempt.status) != ("running",) * 3:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The workflow is no longer running.", 409
                )
            message = await self.record_message(
                transaction,
                current.session_id,
                "assistant",
                blocks,
                turn_id=current.turn_id,
                invocation_id=invocation.id,
                attempt_id=attempt.id,
                agent_name="workflow",
            )
            await execution_event(
                transaction,
                current,
                invocation,
                "message.completed",
                {
                    "message_id": message.id,
                    "version": message.version,
                    "content_digest": message.content_digest,
                },
                attempt.id,
            )

    async def record_message(
        self,
        transaction: Transaction,
        session_id: str,
        role: MessageRole,
        blocks: list[ContentBlock],
        *,
        turn_id: str | None = None,
        invocation_id: str | None = None,
        attempt_id: str | None = None,
        agent_name: str | None = None,
        status: Literal["streaming", "completed", "failed", "superseded"] = "completed",
        source_ids: list[str] | None = None,
    ) -> Message:
        session = await require_session(transaction.connection, session_id)
        if (
            turn_id is not None
            and await transaction.connection.scalar(
                select(tables.turns.c.session_id).where(tables.turns.c.id == turn_id)
            )
            != session_id
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "The turn does not belong to this session.", 422
            )
        now = utc_now()
        message = Message(
            id=new_id("msg"),
            created_at=now,
            updated_at=now,
            session_id=session_id,
            turn_id=turn_id,
            role=role,
            content_blocks=blocks,
            status=status,
            invocation_id=invocation_id,
            attempt_id=attempt_id,
            agent_name=agent_name,
            content_digest=content_digest([block.model_dump(mode="json") for block in blocks]),
            source_ids=source_ids or [],
        )
        await transaction.connection.execute(
            insert(tables.messages).values(
                id=message.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                owner_session_id=session_id,
                turn_id=turn_id,
                invocation_id=invocation_id,
                attempt_id=attempt_id,
                role=role,
                agent_name=agent_name,
                content_json=[block.model_dump(mode="json") for block in blocks],
                content_digest=message.content_digest,
                status=status,
                source_ids=message.source_ids,
            )
        )
        ordinal = 1 + int(
            await transaction.connection.scalar(
                select(func.coalesce(func.max(tables.session_messages.c.ordinal), 0)).where(
                    tables.session_messages.c.session_id == session_id
                )
            )
            or 0
        )
        await transaction.connection.execute(
            insert(tables.session_messages).values(
                session_id=session_id,
                ordinal=ordinal,
                message_id=message.id,
                context_epoch=await message_epoch(
                    transaction, session_id, session["context_epoch"], turn_id, invocation_id
                ),
            )
        )
        await self._save_version(transaction, message)
        return message

    async def _save_version(
        self, transaction: Transaction, message: Message, previous: Message | None = None
    ) -> None:
        await save_message_version(transaction, message, previous)

    async def preserve_version(self, transaction: Transaction, message: Message) -> None:
        await preserve_message_version(transaction, message)

    async def update_message(
        self,
        transaction: Transaction,
        message_id: str,
        blocks: list[ContentBlock],
        status: Literal["streaming", "completed", "failed", "superseded"],
        *,
        publish_withheld: bool = False,
    ) -> Message:
        value = await transaction.connection.scalar(
            select(tables.message_versions.c.snapshot_json)
            .join(
                tables.messages,
                (tables.messages.c.id == tables.message_versions.c.message_id)
                & (tables.messages.c.version == tables.message_versions.c.version),
            )
            .where(tables.messages.c.id == message_id)
        )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Message not found.", 404)
        current = Message.model_validate(value)
        if current.status == status and current.content_blocks == blocks:
            return current
        withheld = (
            publish_withheld
            and current.status == status == "completed"
            and not current.content_blocks
        )
        if current.status != "streaming" and not withheld:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The message is already sealed.", 409)
        content: list[JsonValue] = [block.model_dump(mode="json") for block in blocks]
        updated = current.model_copy(
            update={
                "version": current.version + 1,
                "updated_at": utc_now(),
                "content_blocks": blocks,
                "status": status,
                "content_digest": content_digest(content),
            }
        )
        await transaction.update_versioned(
            tables.messages,
            current.id,
            current.version,
            {
                "updated_at": updated.updated_at.isoformat(),
                "content_json": content,
                "content_digest": updated.content_digest,
                "status": status,
            },
        )
        await self._save_version(transaction, updated, current)
        return updated

    async def get_message(self, message_id: str) -> Message:
        async with self.database.engine.connect() as connection:
            value = await connection.scalar(
                select(tables.message_versions.c.snapshot_json)
                .select_from(
                    tables.session_messages.join(
                        tables.sessions,
                        tables.sessions.c.id == tables.session_messages.c.session_id,
                    )
                    .join(
                        tables.messages,
                        tables.messages.c.id == tables.session_messages.c.message_id,
                    )
                    .join(
                        tables.message_versions,
                        (tables.message_versions.c.message_id == tables.messages.c.id)
                        & (
                            tables.message_versions.c.version
                            == func.coalesce(
                                tables.session_messages.c.frozen_version, tables.messages.c.version
                            )
                        ),
                    )
                )
                .where(tables.messages.c.id == message_id, tables.sessions.c.deleted_at.is_(None))
                .order_by(tables.message_versions.c.version.desc())
                .limit(1)
            )
        if value is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Message not found.", 404)
        return Message.model_validate(value)

    async def get_turn(self, turn_id: str) -> Turn:
        async with self.database.engine.connect() as connection:
            row = (
                (await connection.execute(select(tables.turns).where(tables.turns.c.id == turn_id)))
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Turn not found.", 404)
        values = dict(row)
        values["input"] = values.pop("input_json")
        return Turn.model_validate(values)

    async def list_turns(
        self,
        session_id: str,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        *,
        latest_only: bool = False,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await self._require_session(transaction, session_id)
            query = select(tables.turns).where(tables.turns.c.session_id == session_id)
            ordinal = tables.turns.c.ordinal
            if latest_only:
                query = query.order_by(ordinal.desc()).limit(1)
            else:
                query = query.order_by(ordinal)
            rows = (await transaction.connection.execute(query)).mappings()
            result: list[dict[str, JsonValue]] = []
            for row in rows:
                values = dict(row)
                values["input"] = values.pop("input_json")
                result.append(Turn.model_validate(values).model_dump(mode="json"))
            return result

        filters: dict[str, JsonValue] = {"resource": "turns", "session_id": session_id}
        if latest_only:
            filters["latest_only"] = True
        return await self.paginator.page(
            filters,
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )

    async def _require_session(self, transaction: Transaction, session_id: str) -> None:
        await require_session(transaction.connection, session_id)

    async def list_messages(
        self,
        session_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        role: MessageRole | None = None,
        invocation_id: str | None = None,
    ) -> SnapshotPage:
        messages = MessageSnapshot(session_id, role, invocation_id)
        return await self.paginator.page(
            messages.query(),
            messages,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )

    async def search(
        self,
        query: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        workspace_id: str | None,
        session_id: str | None,
        role: MessageRole | None,
        agent_name: str | None,
    ) -> SnapshotPage:
        try:
            expression = match_expression(query)
        except ValueError as exc:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Enter a searchable keyword.", 422
            ) from exc

        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            hits = await search_message_versions(
                transaction.connection,
                expression,
                workspace_id=workspace_id,
                session_id=session_id,
                role=role,
                agent_name=agent_name,
            )
            return [hit.model_dump(mode="json") for hit in hits]

        return await self.paginator.page(
            {
                "resource": "message_search",
                "query": query,
                "workspace_id": workspace_id,
                "session_id": session_id,
                "role": role,
                "agent_name": agent_name,
            },
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
