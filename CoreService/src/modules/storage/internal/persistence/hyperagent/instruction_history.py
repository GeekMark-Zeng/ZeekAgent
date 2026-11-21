"""Page the receiving session's committed messages and match their host-issued work item."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_tasks import HyperInstructionPage, HyperInstructionReceipt
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import inputs, work_items


async def instruction_page(
    conn: AsyncConnection, task: str, objective: str | None, limit: int, cursor: str | None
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
    m, s, i = messages.c, session_messages.c, inputs.c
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
        .select_from(
            session_messages.join(messages, m.id == s.message_id).join(
                inputs, i.id == m.source_ids[1].as_string()
            )
        )
        .where(
            s.session_id == target.session_id,
            m.owner_session_id == target.session_id,
            m.role == "coordinator",
            m.agent_name == "HyperAgent",
            i.objective_id == target.objective_id,
            i.work_item_id == task,
            i.issuer_kind == "coordinator",
            i.delivery_state == "delivered",
            i.parent_input_id == m.source_ids[0].as_string(),
        )
    )
    if before is not None:
        query_rows = query_rows.where(s.ordinal < before)
    rows = (
        (await conn.execute(query_rows.order_by(s.ordinal.desc()).limit(limit + 1)))
        .mappings()
        .all()
    )
    results = [
        HyperInstructionReceipt.model_validate({k: v for k, v in row.items() if k != "ordinal"})
        for row in rows[:limit]
    ]
    return HyperInstructionPage(
        items=results,
        next_cursor=scope.encode(str(rows[limit - 1].ordinal)) if len(rows) > limit else None,
    )
