"""Freeze message membership without duplicating the entire conversation on every refresh."""

from dataclasses import dataclass

from pydantic import JsonValue
from sqlalchemy import case, func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.tables import list_snapshot_items
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message, MessageRole


@dataclass(frozen=True)
class MessageSnapshot:
    session_id: str
    role: MessageRole | None = None
    invocation_id: str | None = None

    def query(self) -> dict[str, JsonValue]:
        return {
            "resource": "messages",
            "session_id": self.session_id,
            "role": self.role,
            "invocation_id": self.invocation_id,
        }

    async def capture(self, connection: AsyncConnection, snapshot_id: str) -> None:
        # Only an unpinned streaming head can be overwritten in place. Preserve that payload
        # in full. Every other message version is immutable until deletion invalidates cursors.
        version = message_versions.c
        # Keep large bodies out of the row-number window. The immutable branch only needs the
        # covering version index; SQLite evaluates this payload lookup for stream heads alone.
        streaming = message_versions.alias("streaming_head")
        stream_body = (
            select(streaming.c.snapshot_json)
            .where(streaming.c.search_id == version.search_id)
            .correlate(message_versions)
            .scalar_subquery()
        )
        payload = case(
            (messages.c.status == "streaming", stream_body),
            else_=func.json_array(version.message_id, version.version),
        )
        frozen = message_view(self.session_id, self.role, self.invocation_id).with_only_columns(
            literal(snapshot_id),
            func.row_number().over(order_by=session_messages.c.ordinal) - 1,
            payload,
        )
        await connection.execute(
            insert(list_snapshot_items).from_select(
                ["snapshot_id", "ordinal", "payload_json"], frozen
            )
        )

    async def read(
        self, connection: AsyncConnection, snapshot_id: str, offset: int, limit: int
    ) -> list[dict[str, JsonValue]]:
        item, version = list_snapshot_items.c, message_versions.c
        # Older snapshots and captured stream prefixes already contain the complete Message.
        payload = case(
            (func.json_type(item.payload_json) == "array", version.snapshot_json),
            else_=item.payload_json,
        )
        statement = (
            select(payload)
            .select_from(
                list_snapshot_items.outerjoin(
                    message_versions,
                    (version.message_id == func.json_extract(item.payload_json, "$[0]"))
                    & (version.version == func.json_extract(item.payload_json, "$[1]")),
                )
            )
            .where(item.snapshot_id == snapshot_id, item.ordinal >= offset)
            .order_by(item.ordinal)
            .limit(limit)
        )
        rows = await connection.scalars(statement)
        items = []
        for row in rows:
            if row is None:
                raise ServiceError(ErrorCode.SNAPSHOT_EXPIRED, "The list snapshot expired.", 410)
            items.append(Message.model_validate(row).model_dump(mode="json"))
        return items
