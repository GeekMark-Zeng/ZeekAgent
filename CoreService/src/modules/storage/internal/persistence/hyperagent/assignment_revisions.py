"""Transfer a current work item to its next native execution without changing its mandate."""

from sqlalchemy import insert, select, true, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def replace_assignment(
    tx: Transaction, previous: str, run: Run, *, fresh_inputs: bool = False
) -> None:
    limit = run.execution_limit
    if not limit or limit.allowed_model_routes is None:
        return
    a, w, g = assignments.c, work_items.c, objectives.c
    row = (
        await tx.connection.execute(
            select(
                a.id,
                a.input_revision,
                a.settings_revision,
                g.id.label("objective"),
                g.control_epoch,
            )
            .select_from(
                assignments.join(work_items, w.id == a.work_item_id)
                .join(objectives, g.id == w.objective_id)
                .join(runs, runs.c.id == a.run_id)
                .join(sessions, sessions.c.id == w.session_id)
                .join(workspaces, workspaces.c.id == w.workspace_id)
                .join(mandates, mandates.c.id == limit.mandate_id)
            )
            .where(
                a.run_id == previous,
                a.work_item_id == limit.work_item_id,
                a.status == "active",
                a.generation == runs.c.generation,
                a.input_revision == g.input_revision,
                a.settings_revision == w.settings_revision,
                w.input_revision == g.input_revision,
                w.session_id == run.session_id,
                runs.c.session_id == run.session_id,
                w.development_id == run.development_id,
                w.intent == "active",
                w.management_state == "managed",
                g.intent == "active",
                ~g.review_required,
                sessions.c.workspace_id == w.workspace_id,
                sessions.c.archived_at.is_(None),
                sessions.c.deleted_at.is_(None),
                workspaces.c.archived_at.is_(None),
                workspaces.c.deleted_at.is_(None),
                mandates.c.objective_id == g.id,
                mandates.c.status == "active",
                mandates.c.version == limit.mandate_revision,
                ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
                true() if fresh_inputs else ~stale_execution_input(),
            )
        )
    ).one_or_none()
    if not row:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The current work item or its required delivery changed before the new execution.",
            409,
            details={"reason": "managed_assignment_changed"},
        )
    now = utc_now().isoformat()
    await tx.connection.execute(
        update(assignments)
        .where(a.id == row.id)
        .values(
            status="superseded",
            updated_at=now,
            version=a.version + 1,
        )
    )
    await tx.connection.execute(
        insert(assignments).values(
            id=new_id("assignment"),
            work_item_id=limit.work_item_id,
            run_id=run.id,
            generation=run.generation,
            input_revision=row.input_revision,
            settings_revision=row.settings_revision,
            config_digest=run.config_digest,
            run_limit_ref=limit.id,
            mandate_revision=limit.mandate_revision,
            control_epoch=row.control_epoch,
            status="active",
            dispatch_key="execution:" + run.id,
            created_at=now,
            updated_at=now,
        )
    )
    await tx.connection.execute(
        update(work_items)
        .where(w.id == limit.work_item_id)
        .values(
            dispatch_state="dispatched",
            updated_at=now,
            version=w.version + 1,
        )
    )
    version = await tx.connection.scalar(
        update(objectives)
        .where(g.id == row.objective)
        .values(
            closure="open",
            version=g.version + 1,
            updated_at=now,
        )
        .returning(g.version)
    )
    await tx.append_event(
        EventDraft(
            type="hyper.objective.changed",
            payload={"objective_id": row.objective, "version": version},
        )
    )
    tx.may_enable_managed_work = True
    tx.may_unblock_runs = True
