"""Record a workspace status reference in the same transaction as its native event."""

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import workspace_event
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inbox,
    objectives,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.events import EventDraft, StoredEvent


async def report_event(
    tx: Transaction,
    event: StoredEvent,
    *,
    work_item_id: str,
    limit_id: str,
    status: str,
    version: int,
    subject: str,
    source_id: str,
) -> bool:
    owner = (
        await tx.connection.execute(
            select(work_items.c.objective_id, work_items.c.workspace_id)
            .select_from(
                assignments.join(work_items, work_items.c.id == assignments.c.work_item_id).join(
                    objectives, objectives.c.id == work_items.c.objective_id
                )
            )
            .where(
                assignments.c.run_id == event.run_id,
                assignments.c.generation == event.generation,
                assignments.c.work_item_id == work_item_id,
                assignments.c.run_limit_ref == limit_id,
                assignments.c.status == "active",
                work_items.c.session_id == event.session_id,
                work_items.c.management_state == "managed",
                objectives.c.review_required.is_(False),
            )
        )
    ).one_or_none()
    if owner is None:
        return False
    goal = owner.objective_id
    recorded = await tx.connection.scalar(
        insert(inbox)
        .values(
            event_epoch=await database_epoch(tx.connection),
            event_id=event.event_id,
            semantic_key=f"{event.run_id}:{event.generation}:{subject}:{source_id}",
            source_ref=source_id,
            objective_id=goal,
            work_item_id=work_item_id,
            generation=event.generation,
            source_version=version,
            priority=0,
            status="observed",
        )
        .on_conflict_do_nothing()
        .returning(inbox.c.event_id)
    )
    if not recorded:
        return False
    await workspace_event(tx, goal, work_item_id, event, source_id)
    await tx.append_event(
        EventDraft(
            type="hyper.task.changed",
            payload={
                "objective_id": goal,
                "task_id": work_item_id,
                "generation": event.generation,
                "run_status": status,
                "source_version": version,
                **(
                    {"workspace_id": owner.workspace_id}
                    if event.type == "run.finished" and status == "succeeded"
                    else {}
                ),
            },
        )
    )
    return True
