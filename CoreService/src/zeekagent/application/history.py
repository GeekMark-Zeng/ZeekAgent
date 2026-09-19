"""Canonical conversation history with immutable versions and a search projection."""

import json
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import func, insert, select, text

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.resources import (
    ContentBlock,
    Message,
    MessageHit,
    MessageRole,
    Turn,
    UserInput,
)
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.persistence import conversation_tables as tables
from zeekagent.persistence.fork_anchors import anchor_message
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.message_epochs import message_epoch
from zeekagent.persistence.pagination import Paginator
from zeekagent.persistence.resource_scope import require_session
from zeekagent.persistence.search import match_expression, search_tokens
from zeekagent.persistence.transactions import Database, Transaction


class HistoryService:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.paginator = Paginator(database)

    async def record_turn(
        self, transaction: Transaction, session_id: str, input: UserInput
    ) -> Turn:
        session = (
            (
                await transaction.connection.execute(
                    select(tables.sessions).where(tables.sessions.c.id == session_id)
                )
            )
            .mappings()
            .one_or_none()
        )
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
        blocks = [
            ContentBlock(type="text", text=block.text)
            if block.type == "text"
            else ContentBlock(
                type="image", artifact_id=block.artifact_id, data={"detail": block.detail}
            )
            for block in input.content_blocks
        ]
        await self.record_message(transaction, session_id, "user", blocks, turn_id=turn.id)
        return turn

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
        session = (
            (
                await transaction.connection.execute(
                    select(tables.sessions).where(tables.sessions.c.id == session_id)
                )
            )
            .mappings()
            .one_or_none()
        )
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
                pinned=False,
            )
        )
        await self._save_version(transaction, message)
        return message

    async def _save_version(self, transaction: Transaction, message: Message) -> None:
        await anchor_message(transaction, message)
        await transaction.connection.execute(
            insert(tables.message_versions).values(
                message_id=message.id,
                version=message.version,
                snapshot_json=message.model_dump(mode="json"),
            )
        )
        display = "\n".join(block.text for block in message.content_blocks if block.text)
        await transaction.connection.execute(
            text(
                "INSERT INTO zeek_message_search (message_id, version, tokens, display_text) "
                "VALUES (:id, :version, :tokens, :display)"
            ),
            {
                "id": message.id,
                "version": message.version,
                "tokens": " ".join(search_tokens(display)),
                "display": display,
            },
        )

    async def update_message(
        self,
        transaction: Transaction,
        message_id: str,
        blocks: list[ContentBlock],
        status: Literal["streaming", "completed", "failed", "superseded"],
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
        if current.status != "streaming":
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
        await self._save_version(transaction, updated)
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
        self, session_id: str, limit: int, cursor: str | None, snapshot_cursor: str | None
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await self._require_session(transaction, session_id)
            rows = (
                await transaction.connection.execute(
                    select(tables.turns)
                    .where(tables.turns.c.session_id == session_id)
                    .order_by(tables.turns.c.ordinal)
                )
            ).mappings()
            result: list[dict[str, JsonValue]] = []
            for row in rows:
                values = dict(row)
                values["input"] = values.pop("input_json")
                result.append(Turn.model_validate(values).model_dump(mode="json"))
            return result

        return await self.paginator.page(
            {"resource": "turns", "session_id": session_id},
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
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            await self._require_session(transaction, session_id)
            values = (
                await transaction.connection.execute(message_view(session_id, role, invocation_id))
            ).scalars()
            return [Message.model_validate(value).model_dump(mode="json") for value in values]

        return await self.paginator.page(
            {
                "resource": "messages",
                "session_id": session_id,
                "role": role,
                "invocation_id": invocation_id,
            },
            reader,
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
            filters = ["zeek_message_search MATCH :match", "s.deleted_at IS NULL"]
            parameters: dict[str, str] = {"match": expression}
            for column, name, value in (
                ("s.workspace_id", "workspace_id", workspace_id),
                ("sm.session_id", "session_id", session_id),
                ("m.role", "role", role),
                ("m.agent_name", "agent_name", agent_name),
            ):
                if value is not None:
                    filters.append(column + " = :" + name)
                    parameters[name] = value
            rows = (
                await transaction.connection.execute(
                    text(
                        "SELECT v.snapshot_json, zeek_message_search.display_text, "
                        "bm25(zeek_message_search) AS rank FROM zeek_message_search "
                        "JOIN zeek_messages m ON m.id = zeek_message_search.message_id "
                        "JOIN zeek_session_messages sm ON sm.message_id = m.id "
                        "JOIN zeek_sessions s ON s.id = sm.session_id "
                        "JOIN zeek_message_versions v ON v.message_id = m.id "
                        "AND v.version = zeek_message_search.version "
                        "AND v.version = coalesce(sm.frozen_version, m.version) WHERE "
                        + " AND ".join(filters)
                        + " ORDER BY rank, sm.session_id, sm.ordinal"
                    ),
                    parameters,
                )
            ).mappings()
            return [
                MessageHit(
                    message=Message.model_validate(json.loads(row["snapshot_json"])),
                    snippet=row["display_text"][:500],
                    score=-float(row["rank"]),
                ).model_dump(mode="json")
                for row in rows
            ]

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
