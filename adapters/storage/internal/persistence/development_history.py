"""Canonical, epoch-scoped task history shared by recall, projection, and compression."""

from typing import Any

from sqlalchemy import ColumnElement, Select, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence import conversation_tables as history
from zeekagent.adapters.storage.internal.persistence import run_tables as run_tables
from zeekagent.adapters.storage.internal.persistence.development_repository import get_development
from zeekagent.adapters.storage.internal.persistence.development_tables import (
    development_executions,
)
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    nested_invocation_ids,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration


def task_turn_filter(
    development_id: str | ColumnElement[str], *, owned_only: bool = False
) -> ColumnElement[bool]:
    turns = (
        select(run_tables.runs.c.turn_id)
        .join(development_executions, development_executions.c.run_id == run_tables.runs.c.id)
        .where(development_executions.c.development_id == development_id)
    )
    if owned_only:
        return history.messages.c.turn_id.in_(
            turns
        ) & history.session_messages.c.inherited_from.is_(None)
    assigned = select(run_tables.runs.c.turn_id).join(
        development_executions, development_executions.c.run_id == run_tables.runs.c.id
    )
    return or_(
        history.messages.c.turn_id.is_(None),
        history.session_messages.c.inherited_from.is_not(None),
        history.messages.c.turn_id.in_(turns),
        history.messages.c.turn_id.not_in(assigned),
    )


def main_history(session_id: str, epoch: int) -> Select[Any]:
    return message_view(session_id).where(
        history.session_messages.c.context_epoch == epoch,
        or_(
            history.messages.c.invocation_id.is_(None),
            history.messages.c.invocation_id.not_in(nested_invocation_ids()),
        ),
    )


def execution_history(run: Run, configuration: RunConfiguration, ordinal: int) -> Select[Any]:
    future = select(history.turns.c.id).where(
        history.turns.c.session_id == run.session_id, history.turns.c.ordinal > ordinal
    )
    query = main_history(run.session_id, configuration.context_epoch).where(
        or_(history.messages.c.turn_id.is_(None), history.messages.c.turn_id.not_in(future))
    )
    if run.development_id is not None and configuration.replay_preview_id is None:
        limit = run.execution_limit or configuration.execution_limit
        query = query.where(
            task_turn_filter(
                run.development_id,
                owned_only=bool(limit and limit.development_history_only),
            )
        )
    return query


async def task_history(
    connection: AsyncConnection, run: Run, configuration: RunConfiguration
) -> list[Message]:
    if run.development_id is None:
        return []
    development = await get_development(connection, run.development_id)
    if development.session_id != run.session_id:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The task belongs to another session.", 403)
    ordinal = await connection.scalar(
        select(history.turns.c.ordinal).where(history.turns.c.id == run.turn_id)
    )
    if ordinal is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The task turn is unavailable.", 409)
    query = execution_history(run, configuration, ordinal).where(
        history.message_versions.c.snapshot_json["status"].as_string() == "completed",
        history.messages.c.role.in_(["user", "assistant"]),
        history.messages.c.turn_id.is_not(None),
    )
    return [Message.model_validate(value) for value in await connection.scalars(query)]
