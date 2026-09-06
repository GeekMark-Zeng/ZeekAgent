"""Shared canonical message-view queries for history and consistent snapshots."""

from typing import Any

from sqlalchemy import Select, func, select

from zeekagent.domain.resources import MessageRole
from zeekagent.persistence import conversation_tables as tables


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
