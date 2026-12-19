"""Conversation read receipts, independent of approvals, work and goal membership."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import String, delete, func, literal, select, union_all, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    require_visible_chat,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_sources import (
    unread_notification,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    conversation_turns,
    conversations,
    inputs,
    notifications,
    objectives,
)
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_objectives import HyperConversationRead, HyperUnreadMessages
from zeekagent.domain.serialization import content_digest, utc_now

REPLY_MARKER = "hyperagent.unread_reply:"


async def received_reply(conn: AsyncConnection, scope: str, anchor: str, now: str) -> None:
    """Keep one marker per scope. Published notifications already track read revisions."""
    value = {"message": anchor, "at": now}
    statement = insert(service_meta).values(key=REPLY_MARKER + scope, value_json=value)
    await conn.execute(
        statement.on_conflict_do_update(
            index_elements=[service_meta.c.key],
            set_={"value_json": value, "version": service_meta.c.version + 1},
        )
    )


@dataclass(frozen=True, order=True)
class Incoming:
    at: str
    anchor: str
    revision: int


async def promote_chat_replies(conn: AsyncConnection, chat: str, goal: str) -> None:
    """Move the read position along with a discussion promoted into a goal."""
    marker = await conn.scalar(
        select(service_meta.c.value_json).where(service_meta.c.key == REPLY_MARKER + chat)
    )
    if not marker:
        return
    t = conversation_turns.c
    moved = await conn.scalar(
        select(t.id).where(
            t.id == marker["message"].removeprefix("reply-"),
            t.conversation_id == chat,
            t.objective_id == goal,
        )
    )
    if moved:
        await conn.execute(delete(service_meta).where(service_meta.c.key == REPLY_MARKER + chat))
        await conn.execute(
            insert(service_meta)
            .values(key=REPLY_MARKER + goal, value_json=marker)
            .on_conflict_do_nothing(index_elements=[service_meta.c.key])
        )


async def unread_messages(
    conn: AsyncConnection,
    chats: Sequence[str],
    only_scope: str | None = None,
) -> dict[str, list[HyperUnreadMessages]]:
    if not chats:
        return {}
    m, g, n = conversation_goals.c, objectives.c, notifications.c
    scopes = (
        select(
            m.conversation_id.label("chat"),
            m.objective_id.label("goal"),
            m.objective_id.label("scope"),
        )
        .join(objectives, g.id == m.objective_id)
        .where(m.conversation_id.in_(chats), ~g.review_required)
    )
    notices_query = (
        select(
            m.conversation_id, m.objective_id, n.id, n.purpose, n.updated_at, n.semantic_revision
        )
        .select_from(
            conversation_goals.join(objectives, g.id == m.objective_id).join(
                notifications, n.objective_id == m.objective_id
            )
        )
        .where(
            m.conversation_id.in_(chats),
            ~g.review_required,
            unread_notification(),
        )
    )
    pending: dict[tuple[str, str | None], list[Incoming]] = defaultdict(list)
    if only_scope:
        scopes = scopes.where(m.objective_id == only_scope)
        notices_query = notices_query.where(n.objective_id == only_scope)
    for chat, goal, notice, purpose, at, revision in await conn.execute(notices_query):
        prefix = "delivery-" if purpose == "final" else "notice-"
        pending[chat, goal].append(Incoming(at, prefix + notice, revision))

    c = conversations.c
    chat_scope = select(c.id, literal(None, String), c.id).where(c.id.in_(chats))
    if only_scope:
        chat_scope = chat_scope.where(c.id == only_scope)
    owners = union_all(scopes, chat_scope).subquery()
    # Ignore plan-only markers from older clients without mutating saved conversations.
    anchor = service_meta.c.value_json["message"].as_string()
    plan_only = (
        select(inputs.c.id)
        .where(
            inputs.c.id == func.substr(anchor, len("reply-") + 1),
            inputs.c.objective_id == owners.c.goal,
            inputs.c.delivery_state == "proposed",
            anchor.like("reply-%"),
        )
        .correlate(owners, service_meta)
        .exists()
    )
    markers = await conn.execute(
        select(owners.c.chat, owners.c.goal, service_meta.c.value_json, service_meta.c.version)
        .select_from(
            owners.join(service_meta, service_meta.c.key == literal(REPLY_MARKER) + owners.c.scope)
        )
        .where(~plan_only)
    )
    for chat, goal, marker, revision in markers:
        pending[chat, goal].append(Incoming(marker["at"], marker["message"], revision))

    result: dict[str, list[tuple[Incoming, HyperUnreadMessages]]] = defaultdict(list)
    for (chat, goal), messages in pending.items():
        messages.sort()
        latest = messages[-1]
        token = content_digest(
            [chat, goal, [[msg.anchor, msg.revision, msg.at] for msg in messages]]
        )
        result[chat].append(
            (
                latest,
                HyperUnreadMessages(
                    objective_id=goal,
                    message_id=latest.anchor,
                    revision=latest.revision,
                    changed_at=datetime.fromisoformat(latest.at),
                    token=token,
                ),
            )
        )
    return {
        chat: [group for _, group in sorted(groups, key=lambda pair: pair[0], reverse=True)]
        for chat, groups in result.items()
    }


async def mark_conversation_read(
    database: Database,
    chat: str,
    body: HyperConversationRead,
    key: str,
) -> MutationResult:
    async def read(tx: Transaction) -> MutationResult:
        conn = tx.connection
        await require_visible_chat(conn, chat)
        m = conversation_goals.c
        if body.objective_id and not await conn.scalar(
            select(m.objective_id).where(
                m.conversation_id == chat,
                m.objective_id == body.objective_id,
            )
        ):
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404
            )
        groups = (await unread_messages(conn, [chat], body.objective_id or chat)).get(chat, [])
        if any(
            group.objective_id == body.objective_id and group.token == body.token
            for group in groups
        ):
            # A later publication invalidates this read receipt.
            await conn.execute(
                delete(service_meta).where(
                    service_meta.c.key == REPLY_MARKER + (body.objective_id or chat)
                )
            )
            if body.objective_id:
                n = notifications.c
                await conn.execute(
                    update(notifications)
                    .where(
                        n.objective_id == body.objective_id,
                        unread_notification(),
                    )
                    .values(
                        read_revision=n.semantic_revision,
                        version=n.version + 1,
                        updated_at=utc_now().isoformat(),
                    )
                )
            await tx.append_event(
                EventDraft(
                    type="hyper.conversation.changed",
                    payload={"conversation_id": chat, "messages_read": True},
                )
            )
        return MutationResult(status_code=204)

    return await database.mutate(
        "POST",
        f"/api/v1/hyperagent/conversations/{chat}/read",
        key,
        body.model_dump(mode="json"),
        read,
        expected_database_epoch=body.database_epoch,
    )
