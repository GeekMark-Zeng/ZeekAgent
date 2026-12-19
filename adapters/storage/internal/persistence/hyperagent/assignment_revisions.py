"""Transfer a current work item to its next native execution without changing its mandate."""

from sqlalchemy import insert, select, true, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    stale_execution_input,
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now


async def control_boundary(connection: AsyncConnection, run: Run) -> str | None:
    limit = run.execution_limit
    if limit is None or limit.allowed_model_routes is None:
        return None
    a, w, g = assignments.c, work_items.c, objectives.c
    row = (
        await connection.execute(
            select(
                w.control_epoch,
                w.management_state,
                w.input_revision,
                w.settings_revision,
                g.control_epoch.label("parent_epoch"),
                g.input_revision.label("parent_revision"),
                g.review_required,
                a.id,
                a.status,
            )
            .select_from(
                work_items.join(objectives, g.id == w.objective_id).outerjoin(
                    assignments, (a.work_item_id == w.id) & (a.run_id == run.id)
                )
            )
            .where(w.id == limit.work_item_id, w.session_id == run.session_id)
        )
    ).one_or_none()
    if row is None:
        raise changed_control()
    # Private continuations keep their recorded ceiling independently of later objective edits.
    identity = (
        [row.control_epoch, row.management_state]
        if row.management_state == "detached"
        else list(row)
    )
    return content_digest([await database_epoch(connection), run.id, limit.id, *identity])


def changed_control() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The management decision changed. Review the current task.",
        409,
        details={"reason": "managed_control_changed"},
    )


async def require_control_boundary(
    connection: AsyncConnection, run: Run, expected: str | None
) -> None:
    if await control_boundary(connection, run) != expected:
        raise changed_control()


async def retain_detached_run(
    tx: Transaction,
    run_id: str,
    item: str,
    goal: str,
    version: int,
    revision: int,
    epoch: str,
    now: str,
) -> None:
    await tx.connection.execute(
        sqlite_insert(transitions)
        .values(
            id=new_id("hcontrol"),
            objective_id=goal,
            scope_kind="work_item",
            scope_id=item,
            cause_ref=run_id,
            expected_version=version,
            input_revision=revision,
            database_epoch=epoch,
            action="detached_execution",
            status="accepted",
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
    )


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
                w.input_revision,
                w.settings_revision,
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
                runs.c.status.in_(("succeeded", "failed", "cancelled")),
                ~unsettled_work,
                ~select(transitions.c.id)
                .where(
                    transitions.c.scope_kind == "work_item",
                    transitions.c.scope_id == w.id,
                    transitions.c.action == "restart_with_settings",
                    transitions.c.input_revision == w.input_revision,
                    transitions.c.status == "pending",
                    transitions.c.expected_version == w.settings_revision,
                )
                .exists(),
                assignment_in_plan(w.input_revision),
                a.settings_revision <= w.settings_revision,
                current_task_plan(),
                w.session_id == run.session_id,
                runs.c.session_id == run.session_id,
                w.development_id == run.development_id,
                w.intent == "active",
                w.management_state == "managed",
                g.intent == "active",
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
    if row is None and not fresh_inputs:
        # A user's private retry inherits the recorded ceiling. It may only descend from an
        # execution actually released by the user, never an older, more permissive assignment.
        epoch = await database_epoch(tx.connection)
        detached = (
            await tx.connection.execute(
                select(w.objective_id, w.version, w.input_revision)
                .join(transitions, transitions.c.scope_id == w.id)
                .join(runs, runs.c.id == transitions.c.cause_ref)
                .where(
                    w.id == limit.work_item_id,
                    w.management_state == "detached",
                    w.session_id == run.session_id,
                    w.development_id == run.development_id,
                    runs.c.id == previous,
                    runs.c.session_id == run.session_id,
                    transitions.c.scope_kind == "work_item",
                    transitions.c.objective_id == w.objective_id,
                    transitions.c.action == "detached_execution",
                    transitions.c.status == "accepted",
                    transitions.c.database_epoch == epoch,
                )
            )
        ).one_or_none()
        if detached:
            await retain_detached_run(
                tx,
                run.id,
                limit.work_item_id,
                detached.objective_id,
                detached.version,
                detached.input_revision,
                epoch,
                utc_now().isoformat(),
            )
            return
    if row is None:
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
