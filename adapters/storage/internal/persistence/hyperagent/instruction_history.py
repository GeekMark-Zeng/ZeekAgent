"""Page the receiving session's committed messages and match their host-issued work item."""

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.selectable import Subquery

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.instruction_replies import (
    compact_excerpt,
    instruction_replies,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_passages import (
    FOLLOWUP_HEADING,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session
from zeekagent.adapters.storage.internal.persistence.transactions import database_epoch
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_source_text import addressed_instructions, may_hide_action
from zeekagent.domain.hyper_tasks import (
    INSTRUCTION_REPLY_LENGTH,
    HyperInstructionPage,
    HyperInstructionReceipt,
    HyperInstructionSource,
)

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


def verified_passages() -> Subquery:
    """Only expose text present both in the authorized recipient and at the original offsets."""
    excerpt = messages.alias("forwarded_excerpt")
    member = session_messages.alias("excerpt_membership")
    original = inputs.alias("passage_source")
    e, source = excerpt.c, original.c
    blocks = func.json_each(e.content_json).table_valued("key", "value")
    value = blocks.c.value
    start = func.json_extract(value, "$.data.start_offset")
    end = func.json_extract(value, "$.data.end_offset")
    body = func.json_extract(value, "$.text")
    return (
        select(
            e.id,
            e.owner_session_id,
            e.turn_id,
            e.version,
            e.content_digest,
            source.id.label("input_id"),
            source.objective_id,
            blocks.c.key,
            body.label("body"),
        )
        .select_from(
            excerpt.join(
                member, (member.c.session_id == e.owner_session_id) & (member.c.message_id == e.id)
            )
            .join(blocks, func.json_extract(value, "$.type") == "text")
            .join(original, func.json_extract(value, "$.data.input_id") == source.id)
        )
        .where(
            e.role == "user",
            e.status == "completed",
            member.c.frozen_version.is_(None) | (member.c.frozen_version == e.version),
            (e.source_ids[0].as_string() == source.id) | (e.source_ids[1].as_string() == source.id),
            source.issuer_kind == "user",
            func.json_extract(value, "$.data.kind") == "coordination_source_excerpt",
            func.json_extract(value, "$.data.revision") == source.input_revision,
            start >= 0,
            end > start,
            end <= func.length(source.text),
            func.substr(source.text, start + 1, end - start) == body,
        )
        .subquery()
    )


async def followup_excerpts(
    conn: AsyncConnection, task: str, session: str, commands: list[str]
) -> dict[str, str]:
    passages = verified_passages()
    p, w = passages.c, work_items.c
    query = (
        select(i.id, func.substr(p.body, 1, 4096).label("body"))
        .select_from(
            delivered_instructions.join(work_items, w.id == i.work_item_id)
            .join(objectives, objectives.c.id == i.objective_id)
            .join(
                sessions,
                (sessions.c.id == w.session_id) & (sessions.c.workspace_id == w.workspace_id),
            )
            .join(workspaces, workspaces.c.id == w.workspace_id)
            .join(passages, (p.owner_session_id == s.session_id) & (p.turn_id == m.turn_id))
        )
        .where(
            i.id.in_(commands),
            w.id == task,
            w.objective_id == i.objective_id,
            w.session_id == session,
            s.session_id == session,
            s.frozen_version.is_(None) | (s.frozen_version == m.version),
            p.input_id == i.parent_input_id,
            p.objective_id == i.objective_id,
            ~task_requires_review(),
            sessions.c.deleted_at.is_(None),
            workspaces.c.deleted_at.is_(None),
        )
        .order_by(s.ordinal, p.key)
    )
    excerpts: dict[str, str] = {}
    for row in await conn.execute(query):
        body = row.body.strip()
        if not body or row.id in excerpts:
            continue
        # A long absolute address can otherwise consume the entire preview.
        if len(body) > INSTRUCTION_REPLY_LENGTH and may_hide_action(body):
            address = next(addressed_instructions(body), None)
            if address and address[1] == 0:
                body = body[address[2] :].lstrip() or body
        excerpts[row.id] = compact_excerpt(body)
    return excerpts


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
    excerpts = {}
    if include_replies and page:
        replies = await instruction_replies(conn, task, {row.turn_id for row in page})
        followups = [row.id for row in page if row.text.partition("\n")[0] == FOLLOWUP_HEADING]
        if followups:
            excerpts = await followup_excerpts(conn, task, target.session_id, followups)
    results = [
        HyperInstructionReceipt.model_validate(
            {
                **{key: value for key, value in row.items() if key != "ordinal"},
                "source_excerpt": excerpts.get(row.id),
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
        excerpt = verified_passages()
        e = excerpt.c
        forwarded = (
            query.join(excerpt, (e.owner_session_id == s.session_id) & (e.turn_id == m.turn_id))
            .where(
                e.id == message,
                e.version == version,
                e.content_digest == digest,
                e.input_id == original.c.id,
            )
            .order_by(e.key)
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
