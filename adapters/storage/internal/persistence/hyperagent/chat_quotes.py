"""Resolve transcript anchors within the conversation that accepted the reply."""

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    conversation_goals,
    conversation_turns,
    inputs,
    notifications,
    objectives,
    workspace_reports,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_message_quote import HyperMessageQuote


async def scoped_quote(
    conn: AsyncConnection, conversation: str | None, quote: HyperMessageQuote
) -> HyperMessageQuote:
    message = quote.message_id
    kind, _, suffix = message.partition("-")
    if conversation:
        if kind not in {"notice", "delivery", "progress", "unaccepted"}:
            turns = conversation_turns.c
            query = select(turns.objective_id, turns.input_id).where(
                turns.conversation_id == conversation,
                turns.id == (suffix if kind == "reply" else message),
            )
            if kind == "reply":
                query = query.where(turns.status != "pending")
            turn = (await conn.execute(query)).one_or_none()
            if turn:
                if turn.input_id:
                    message = ("reply-" if kind == "reply" else "") + turn.input_id
                return quote.model_copy(
                    update={
                        "message_id": message,
                        "objective_id": turn.objective_id,
                        "source_task_id": None,
                    }
                )
        goals = conversation_goals.c
        source: Select[tuple[str]]
        if kind in {"notice", "delivery"}:
            notice = notifications.c
            source = select(notice.objective_id).where(
                notice.id == suffix,
                notice.status == "published",
            )
            if kind == "delivery":
                source = source.where(notice.purpose == "final")
        elif kind == "progress":
            report = workspace_reports.c
            source = select(report.objective_id).where(
                report.id == suffix, report.kind == "progress"
            )
        elif kind == "unaccepted":
            source = select(objectives.c.id).where(objectives.c.id == suffix)
        else:
            item = inputs.c
            source = select(item.objective_id).where(
                item.id == (suffix if kind == "reply" else message)
            )
        goal = await conn.scalar(
            select(goals.objective_id)
            .join(objectives, goals.objective_id == objectives.c.id)
            .where(
                goals.conversation_id == conversation,
                goals.objective_id == source.scalar_subquery(),
                ~objectives.c.review_required,
            )
        )
        if goal:
            task = None
            if kind == "progress":
                task = await conn.scalar(
                    select(workspace_reports.c.work_item_id).where(
                        workspace_reports.c.id == suffix,
                        workspace_reports.c.objective_id == goal,
                    )
                )
            return quote.model_copy(update={"objective_id": goal, "source_task_id": task})
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "Quoted message is unavailable in this conversation.",
        409,
        details={"reason": "quote_unavailable"},
    )
