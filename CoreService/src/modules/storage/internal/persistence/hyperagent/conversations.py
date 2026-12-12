"""Store chat membership separately from objective execution, authorization and evidence."""

from collections.abc import Sequence

from sqlalchemy import func, insert, select, tuple_, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_objectives import (
    HyperConversation,
    HyperConversationPage,
    HyperObjectivePage,
    HyperObjectiveSummary,
)
from zeekagent.domain.serialization import new_id
from zeekagent.modules.storage.internal.persistence.hyperagent.completion import current_completion
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_activity import (
    unread_messages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_topics import (
    current_topics,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_visibility import (
    require_visible_chat,
    require_visible_objective,
    retired_chat,
    retired_objective,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.objective_details import (
    OBJECTIVE_FIELDS,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.objective_titles import (
    display_titles,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.planning_reads import input_decision
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    conversations,
    inputs,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.job_tables import plan_headings
from zeekagent.modules.storage.internal.persistence.transactions import Database

SUMMARY_TITLE_LIMIT = 64
chat_fields = conversations.c
memberships = conversation_goals.c
goal_fields = objectives.c
first_plan_summary = (
    select(plan_headings.c.summary)
    .select_from(
        inputs.join(transitions, input_decision()).join(
            plan_headings, plan_headings.c.id == transitions.c.job_id
        )
    )
    .where(
        inputs.c.objective_id == goal_fields.id,
        inputs.c.issuer_kind == "user",
        transitions.c.status == "proposed",
    )
    .order_by(inputs.c.input_revision)
    .limit(1)
    .correlate(objectives)
    .scalar_subquery()
)
chat_query = select(
    chat_fields.id,
    func.coalesce(goal_fields.title, chat_fields.title).label("title"),
    goal_fields.id.label("origin"),
    first_plan_summary.label("plan_summary"),
    chat_fields.latest_objective_id,
    chat_fields.objective_count,
    chat_fields.created_at,
    chat_fields.updated_at,
).select_from(conversations.outerjoin(objectives, goal_fields.id == chat_fields.first_objective_id))


def missing() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "HyperAgent conversation not found.", 404)


async def create_membership(
    conn: AsyncConnection, goal: str, conversation: str | None, new_conversation: bool, now: str
) -> None:
    if conversation is None:
        chat = new_id("hchat")
        title = await conn.scalar(select(goal_fields.title).where(goal_fields.id == goal))
        await conn.execute(
            insert(conversations).values(
                id=chat,
                first_objective_id=goal,
                latest_objective_id=goal,
                objective_count=1,
                title=title,
                created_at=now,
                updated_at=now,
            )
        )
        mode = "new" if new_conversation else "automatic"
    else:
        chat, mode = conversation, "existing"
        found = await conn.scalar(
            update(conversations)
            .where(chat_fields.id == chat, ~retired_chat(chat_fields.id))
            .values(
                first_objective_id=func.coalesce(chat_fields.first_objective_id, goal),
                latest_objective_id=goal,
                objective_count=chat_fields.objective_count + 1,
                updated_at=now,
            )
            .returning(chat_fields.id)
        )
        if found is None:
            raise missing()
    await conn.execute(
        insert(conversation_goals).values(
            objective_id=goal, conversation_id=chat, creation_mode=mode
        )
    )


async def same_creation(
    conn: AsyncConnection,
    goal: str,
    conversation: str | None,
    new_conversation: bool,
    *,
    routed: bool,
) -> bool:
    if routed:
        return conversation is None and not new_conversation
    mode = "existing" if conversation else "new" if new_conversation else "automatic"
    selected = select(memberships.objective_id).where(
        memberships.objective_id == goal, memberships.creation_mode == mode
    )
    if conversation:
        selected = selected.where(memberships.conversation_id == conversation)
    return await conn.scalar(selected) is not None


async def record_activity(conn: AsyncConnection, goal: str, now: str) -> None:
    await require_visible_objective(conn, goal)
    chat = (
        select(memberships.conversation_id)
        .where(memberships.objective_id == goal)
        .scalar_subquery()
    )
    await conn.execute(
        update(conversations)
        .where(chat_fields.id == chat)
        .values(latest_objective_id=goal, updated_at=now)
    )


async def summaries(
    conn: AsyncConnection,
    rows: Sequence[RowMapping],
    include_activity: bool,
) -> list[HyperConversation]:
    ids = [row.id for row in rows]
    unread = await unread_messages(conn, ids) if include_activity else {}
    topics = await current_topics(conn, ids) if include_activity else {}
    planned = {row.origin: " ".join((row.plan_summary or "").split()) for row in rows}
    titles = await display_titles(
        conn, {row.origin: row.title for row in rows if row.origin and not planned[row.origin]}
    )
    for origin, summary in planned.items():
        if summary:
            titles[origin] = (
                summary
                if len(summary) <= SUMMARY_TITLE_LIMIT
                else summary[: SUMMARY_TITLE_LIMIT - 1].rstrip() + "\u2026"
            )
    return [
        HyperConversation(
            id=row.id,
            title=titles[row.origin] if row.origin else row.title,
            latest_objective_id=row.latest_objective_id,
            objective_count=row.objective_count,
            created_at=row.created_at,
            updated_at=row.updated_at,
            topic=topics.get(row.id),
            unread=unread.get(row.id, []) if include_activity else None,
        )
        for row in rows
    ]


async def get_chat(
    conn: AsyncConnection, identity: str, include_activity: bool = False
) -> HyperConversation:
    rows = (
        (
            await conn.execute(
                chat_query.where(chat_fields.id == identity, ~retired_chat(chat_fields.id))
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        raise missing()
    return (await summaries(conn, rows, include_activity))[0]


async def chat_page(
    conn: AsyncConnection,
    limit: int,
    cursor: str | None,
    include_activity: bool = False,
) -> HyperConversationPage:
    scope = await DirectoryCursor.for_query(conn, "conversations", None)
    query = chat_query.where(~retired_chat(chat_fields.id))
    if cursor:
        stamp, identity = scope.after(cursor).split("|")
        query = query.where(tuple_(chat_fields.updated_at, chat_fields.id) < (stamp, identity))
    rows = (
        (
            await conn.execute(
                query.order_by(chat_fields.updated_at.desc(), chat_fields.id.desc()).limit(
                    limit + 1
                )
            )
        )
        .mappings()
        .all()
    )
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = scope.encode(last.updated_at + "|" + last.id)
    return HyperConversationPage(
        items=await summaries(conn, rows[:limit], include_activity), next_cursor=next_cursor
    )


async def objective_page(
    conn: AsyncConnection, limit: int, cursor: str | None, conversation: str | None
) -> HyperObjectivePage:
    scope = await DirectoryCursor.for_query(conn, "objectives", conversation)
    position = memberships.position if conversation else goal_fields.position
    statement = select(*OBJECTIVE_FIELDS, position.label("position")).select_from(objectives)
    if conversation:
        await require_visible_chat(conn, conversation)
        statement = statement.join(
            conversation_goals, memberships.objective_id == goal_fields.id
        ).where(memberships.conversation_id == conversation)
    else:
        statement = statement.where(~retired_objective(goal_fields.id))
    if cursor:
        statement = statement.where(position < int(scope.after(cursor)))
    rows = (
        (await conn.execute(statement.order_by(position.desc()).limit(limit + 1))).mappings().all()
    )
    titles = await display_titles(conn, {row.id: row.title for row in rows[:limit]})
    items = []
    for row in rows[:limit]:
        item = HyperObjectiveSummary.model_validate(
            {name: row[name] for name in HyperObjectiveSummary.model_fields}
        )
        item.title = titles[row.id]
        if item.closure == "completed" and not await current_completion(conn, item.id):
            item.closure = "open"
        items.append(item)
    return HyperObjectivePage(
        items=items,
        next_cursor=scope.encode(str(rows[limit - 1].position)) if len(rows) > limit else None,
    )


class ConversationDirectory:
    """Read the chat list and objective history from consistent snapshots."""

    def __init__(self, database: Database):
        self.database = database

    async def list(
        self, limit: int, cursor: str | None, conversation: str | None = None
    ) -> HyperObjectivePage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await objective_page(conn, limit, cursor, conversation)

    async def conversations(
        self, limit: int, cursor: str | None, include_activity: bool = False
    ) -> HyperConversationPage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await chat_page(conn, limit, cursor, include_activity)

    async def conversation(
        self, identity: str, include_activity: bool = False
    ) -> HyperConversation:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await get_chat(conn, identity, include_activity)
