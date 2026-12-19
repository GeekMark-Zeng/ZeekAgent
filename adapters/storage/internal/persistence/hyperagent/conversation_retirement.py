"""Retire a chat and its coordination without deleting any workspace execution history."""

from datetime import datetime

from sqlalchemy import delete, insert, literal, or_, select, union_all, update

from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_activity import (
    REPLY_MARKER,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    RETIRED_CHAT,
    retired_chat,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversations import missing
from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import DELIVER
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    conversation_goals,
    conversation_turns,
    conversations,
    inputs,
    inquiries,
    notifications,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import utc_now


def busy() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "This conversation still has work in progress or pending recovery.",
        409,
        details={"reason": "coordination_conversation_busy"},
    )


async def retire_conversation(
    database: Database, identity: str, epoch: str, updated_at: datetime, key: str
) -> MutationResult:
    async def remove(tx: Transaction) -> MutationResult:
        connection = tx.connection
        chat = conversations.c
        observed = await connection.scalar(
            select(chat.updated_at).where(chat.id == identity, ~retired_chat(chat.id))
        )
        if observed is None:
            raise missing()
        if datetime.fromisoformat(observed) != updated_at:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT,
                "The conversation changed. Review it before deleting.",
                412,
                details={"reason": "coordination_conversation_changed"},
            )
        members = conversation_goals.c
        goals = select(members.objective_id).where(members.conversation_id == identity)
        a, w, r, t = assignments.c, work_items.c, runs.c, transitions.c
        active = (
            select(r.id)
            .select_from(
                work_items.join(assignments, a.work_item_id == w.id).join(runs, a.run_id == r.id)
            )
            .where(
                w.objective_id.in_(goals),
                a.status.in_(("active", "review_required")),
                or_(r.status.not_in(("succeeded", "failed", "cancelled")), unsettled_work),
            )
        )
        reservations = select(t.id).where(t.objective_id.in_(goals), t.status == "leased")
        if await connection.scalar(select(or_(active.exists(), reservations.exists()))):
            raise busy()

        turns = conversation_turns.c
        scopes = union_all(
            select(turns.job_id).where(turns.conversation_id == identity),
            select(t.job_id).where(t.objective_id.in_(goals)),
            select(inquiries.c.job_id).where(inquiries.c.objective_id.in_(goals)),
        )
        j = jobs.c
        pending = (
            await connection.execute(
                select(j.id, j.status).where(
                    j.status.in_(
                        ("queued", "running", "cancelling", "waiting_approval", "recovery_required")
                    ),
                    j.id.in_(scopes),
                )
            )
        ).all()
        if any(job.status != "queued" for job in pending):
            raise busy()
        job_service = JobService(database)
        for job in pending:
            await job_service.request_cancel(tx, job.id)

        now = utc_now().isoformat()
        affected = (t.objective_id.in_(goals)) & t.status.in_(("pending", "held"))
        await connection.execute(
            update(inputs)
            .where(
                inputs.c.objective_id.in_(goals),
                inputs.c.id.in_(
                    select(t.cause_ref).where(affected, t.action.in_(("coordinate_input", DELIVER)))
                ),
            )
            .values(delivery_state="cancelled")
        )
        await connection.execute(
            update(transitions)
            .where(affected)
            .values(status="cancelled", reason="stopped", updated_at=now, version=t.version + 1)
        )
        g = objectives.c
        await connection.execute(
            update(objectives)
            .where(g.id.in_(goals), g.intent != "stopped")
            .values(
                intent="stopped",
                control_epoch=g.control_epoch + 1,
                version=g.version + 1,
                updated_at=now,
            )
        )
        n = notifications.c
        await connection.execute(
            update(notifications)
            .where(n.objective_id.in_(goals), n.status.in_(("aggregating", "staged")))
            .values(status="superseded", version=n.version + 1, updated_at=now)
        )
        goal_markers = select(literal(REPLY_MARKER) + members.objective_id).where(
            members.conversation_id == identity
        )
        await connection.execute(
            delete(service_meta).where(
                (service_meta.c.key == REPLY_MARKER + identity)
                | service_meta.c.key.in_(goal_markers)
            )
        )
        await connection.execute(
            insert(service_meta).values(key=RETIRED_CHAT + identity, value_json={"deleted_at": now})
        )
        await tx.append_event(
            EventDraft(
                type="hyper.conversation.changed",
                payload={"conversation_id": identity, "deleted": True},
            )
        )
        return MutationResult(status_code=204)

    return await database.mutate(
        "DELETE",
        f"/api/v1/hyperagent/conversations/{identity}",
        key,
        {"database_epoch": epoch, "updated_at": updated_at.isoformat()},
        remove,
        expected_database_epoch=epoch,
    )
