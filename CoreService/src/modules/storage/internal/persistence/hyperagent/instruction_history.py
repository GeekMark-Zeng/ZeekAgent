"""Page the receiving session's committed messages and match their host-issued work item."""

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_tasks import (
    HyperInstructionPage,
    HyperInstructionReceipt,
    HyperInstructionSource,
)
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.modules.storage.internal.persistence.hyperagent.instruction_replies import (
    instruction_replies,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import inputs, work_items
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.transactions import database_epoch

# Both directions of navigation use the same host-issued delivery and owning transcript.
m, s, i = messages.c, session_messages.c, inputs.c
delivered_instructions = session_messages.join(
    messages, and_(m.id == s.message_id, m.owner_session_id == s.session_id)
).join(
    inputs,
    and_(
        i.id == m.source_ids[1].as_string(),
        i.parent_input_id == m.source_ids[0].as_string(),
        m.role == "coordinator",
        m.agent_name == "HyperAgent",
        i.issuer_kind == "coordinator",
        i.delivery_state == "delivered",
    ),
)


async def instruction_page(
    conn: AsyncConnection,
    task: str,
    objective: str | None,
    limit: int,
    cursor: str | None,
    *,
    include_replies: bool = False,
) -> HyperInstructionPage:
    query = select(work_items.c.objective_id, work_items.c.session_id).where(
        work_items.c.id == task
    )
    if objective is not None:
        query = query.where(work_items.c.objective_id == objective)
    target = (await conn.execute(query)).one_or_none()
    if not target:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination work item not found.", 404)
    scope = await DirectoryCursor.for_query(
        conn, "task_instructions", f"{target.objective_id}:{task}"
    )
    before = int(scope.after(cursor)) if cursor else None
    if not target.session_id:
        return HyperInstructionPage(items=[])
    # Seek within this session, then look up each instruction and its recorded source by ID.
    query_rows = (
        select(
            s.ordinal,
            i.id,
            i.parent_input_id.label("source_input_id"),
            i.input_revision,
            m.id.label("message_id"),
            m.version.label("message_version"),
            m.content_digest.label("message_digest"),
            m.turn_id,
            m.content_json[0]["text"].as_string().label("text"),
            m.created_at.label("delivered_at"),
        )
        .select_from(delivered_instructions)
        .where(
            s.session_id == target.session_id,
            i.objective_id == target.objective_id,
            i.work_item_id == task,
        )
    )
    if before is not None:
        query_rows = query_rows.where(s.ordinal < before)
    rows = (
        (await conn.execute(query_rows.order_by(s.ordinal.desc()).limit(limit + 1)))
        .mappings()
        .all()
    )
    page = rows[:limit]
    replies = {}
    if include_replies and page:
        replies = await instruction_replies(conn, task, {row.turn_id for row in page})
    results = [
        HyperInstructionReceipt.model_validate(
            {
                **{key: value for key, value in row.items() if key != "ordinal"},
                "reply": replies.get(row.turn_id),
            }
        )
        for row in page
    ]
    return HyperInstructionPage(
        items=results,
        next_cursor=scope.encode(str(rows[limit - 1].ordinal)) if len(rows) > limit else None,
    )


async def instruction_source(
    conn: AsyncConnection, session: str, message: str, version: int, digest: str
) -> HyperInstructionSource:
    receiver = await require_session(conn, session)
    original = inputs.alias("original_input")
    query = (
        select(original.c.objective_id, original.c.id, original.c.input_revision)
        .select_from(
            delivered_instructions.join(work_items, work_items.c.id == i.work_item_id).join(
                original, original.c.objective_id == i.objective_id
            )
        )
        .where(
            s.session_id == session,
            s.frozen_version.is_(None) | (s.frozen_version == m.version),
            work_items.c.workspace_id == receiver["workspace_id"],
            work_items.c.objective_id == i.objective_id,
            original.c.issuer_kind == "user",
        )
    )
    direct = query.where(
        m.id == message,
        m.version == version,
        m.content_digest == digest,
        original.c.id == i.parent_input_id,
    )
    row = (await conn.execute(direct)).one_or_none()
    if row is None:
        # One delivery may carry verbatim excerpts from earlier revisions of the same goal.
        # The host's receipt binds the turn to the goal; the excerpt identifies the original.
        excerpt = messages.alias("forwarded_excerpt")
        member = session_messages.alias("excerpt_membership")
        e = excerpt.c
        blocks = func.json_each(e.content_json).table_valued("key", "value")
        value = blocks.c.value
        start = func.json_extract(value, "$.data.start_offset")
        end = func.json_extract(value, "$.data.end_offset")
        forwarded = (
            query.join(excerpt, (e.owner_session_id == s.session_id) & (e.turn_id == m.turn_id))
            .join(
                member, (member.c.session_id == e.owner_session_id) & (member.c.message_id == e.id)
            )
            .join(blocks, func.json_extract(value, "$.data.input_id") == original.c.id)
            .where(
                e.id == message,
                e.version == version,
                e.content_digest == digest,
                e.role == "user",
                e.status == "completed",
                member.c.frozen_version.is_(None) | (member.c.frozen_version == e.version),
                (e.source_ids[0].as_string() == original.c.id)
                | (e.source_ids[1].as_string() == original.c.id),
                func.json_extract(value, "$.type") == "text",
                func.json_extract(value, "$.data.kind") == "coordination_source_excerpt",
                func.json_extract(value, "$.data.revision") == original.c.input_revision,
                start >= 0,
                end > start,
                end <= func.length(original.c.text),
                func.substr(original.c.text, start + 1, end - start)
                == func.json_extract(value, "$.text"),
            )
            .order_by(blocks.c.key)
            .limit(1)
        )
        row = (await conn.execute(forwarded)).one_or_none()
    if row is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "Original coordination request unavailable.", 404
        )
    return HyperInstructionSource(
        objective_id=row.objective_id,
        input_id=row.id,
        input_revision=row.input_revision,
        database_epoch=await database_epoch(conn),
    )
