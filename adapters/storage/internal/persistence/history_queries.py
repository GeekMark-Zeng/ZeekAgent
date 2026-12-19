"""Shared canonical message-view queries for history and consistent snapshots."""

from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import conversation_tables as tables
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message, MessageRole


async def coordinator_started_turn(connection: AsyncConnection, session: str, turn: str) -> bool:
    m, s = tables.messages.c, tables.session_messages.c
    first_role = await connection.scalar(
        select(m.role)
        .select_from(tables.messages.join(tables.session_messages, s.message_id == m.id))
        .where(m.turn_id == turn, m.owner_session_id == session, s.session_id == session)
        .order_by(s.ordinal)
        .limit(1)
    )
    return first_role == "coordinator"


async def latest_message(connection: AsyncConnection, message_id: str) -> Message:
    value = await connection.scalar(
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
    return Message.model_validate(value)


def message_view(
    session_id: str, role: MessageRole | None = None, invocation_id: str | None = None
) -> Select[Any]:
    statement = (
        select(tables.message_versions.c.snapshot_json)
        .select_from(
            tables.session_messages.join(
                tables.messages, tables.messages.c.id == tables.session_messages.c.message_id
            ).join(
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
        .where(tables.session_messages.c.session_id == session_id)
    )
    if role is not None:
        statement = statement.where(tables.messages.c.role == role)
    if invocation_id is not None:
        statement = statement.where(tables.messages.c.invocation_id == invocation_id)
    return statement.order_by(tables.session_messages.c.ordinal)
