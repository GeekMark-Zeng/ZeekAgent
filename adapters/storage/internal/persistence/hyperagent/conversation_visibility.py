"""Keep retired coordination records available for provenance without reopening their chats."""

from sqlalchemy import ColumnElement, literal, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    conversations,
)
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.domain.errors import ErrorCode, ServiceError

RETIRED_CHAT = "hyperagent.retired_conversation:"


def goals_in_chat(identity: str) -> Select[tuple[str]]:
    members = conversation_goals.c
    return select(members.objective_id).where(members.conversation_id == identity)


def retired_chat(identity: str | ColumnElement[str]) -> ColumnElement[bool]:
    return (
        select(service_meta.c.key)
        .where(service_meta.c.key == literal(RETIRED_CHAT) + identity)
        .correlate_except(service_meta)
        .exists()
    )


def retired_objective(identity: str | ColumnElement[str]) -> ColumnElement[bool]:
    members = conversation_goals.c
    return (
        select(members.objective_id)
        .where(members.objective_id == identity, retired_chat(members.conversation_id))
        .correlate_except(conversation_goals)
        .exists()
    )


async def require_visible_objective(connection: AsyncConnection, identity: str) -> None:
    if await connection.scalar(select(retired_objective(identity))):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)


async def require_visible_chat(connection: AsyncConnection, identity: str) -> None:
    c = conversations.c
    if not await connection.scalar(select(c.id).where(c.id == identity, ~retired_chat(c.id))):
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "HyperAgent conversation not found.", 404)
