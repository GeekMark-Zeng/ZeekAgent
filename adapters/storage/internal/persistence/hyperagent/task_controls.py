"""Commit user control of one work item independently of slow project execution."""

from sqlalchemy import and_, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.assignment_revisions import (
    retain_detached_run,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_settings import RESTART
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_summary import (
    publish_execution_summary,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    RECHECK_COMPLETION,
    activate_deferred,
    has_optional,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_plan_revision,
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import require_activation
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_continuations import (
    CONTINUE,
    request_checkpoint,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
    DEFERRED,
    QUEUE_STATES,
    START_DEFERRED,
    readiness_values,
    retain_deferred_tasks,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_access
from zeekagent.adapters.storage.internal.persistence.run_repository import (
    run_event,
    run_record,
    run_row,
    save_run,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_tasks import (
    HyperTaskControlReceipt,
    HyperTaskControlRequest,
    HyperTaskPriorityPatch,
    HyperTaskPriorityReceipt,
    TaskControl,
    TaskManagement,
)
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.tool_permissions import narrower_permission


def conflict(reason: str, message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409, details={"reason": reason})


async def validate_resume(tx: Transaction, item: RowMapping, bound: RowMapping | None) -> None:
    if (
        item.parent_intent != "active"
        or item.review_required
        or item.input_revision != item.revision
    ):
        raise conflict(
            "parent_control_changed", "The current objective must allow this work item to continue."
        )
    if item.archived or item.deleted:
        raise conflict("workspace_unavailable", "The workspace is unavailable.")
    authorized = await tx.connection.scalar(
        select(mandates.c.id)
        .select_from(inputs.join(mandates, active_source_mandate))
        .where(
            inputs.c.id
            == select(target_resolutions.c.source_input_id)
            .where(
                target_resolutions.c.work_item_id == item.id,
                target_resolutions.c.input_revision == item.input_revision,
                target_resolutions.c.objective_id == item.objective_id,
            )
            .scalar_subquery(),
            inputs.c.objective_id == item.objective_id,
            inputs.c.issuer_kind == "user",
        )
    )
    if not authorized:
        raise conflict(
            "source_dispatch_not_authorized", "The original workspace mandate is unavailable."
        )
    if not item.session_id:
        return
    if not bound or bound.assignment_state != "active" or not bound.session_available:
        raise conflict(
            "run_limit_unverified", "The original execution and its permission record need review."
        )
    blocked = (
        select(operations.c.id).where(
            operations.c.run_id == bound.id, operations.c.status == "unknown"
        )
        if bound.status == "running"
        else select(runs.c.id).where(runs.c.id == bound.id, unsettled_work)
    )
    if bound.status in {"cancelling", "recovery_required"} or await tx.connection.scalar(
        blocked.limit(1)
    ):
        raise conflict(
            "execution_needs_review",
            "Settle the pending effects or recovery before resuming this work item.",
        )
    if item.intent == "stopped" and bound.status not in {"succeeded", "failed", "cancelled"}:
        raise conflict(
            "execution_still_stopping",
            "Wait for the original execution to finish stopping.",
        )


async def detach_execution(tx: Transaction, item: RowMapping, bound: RowMapping, now: str) -> None:
    session_level, limit = await read_run_access(tx.connection, item.session_id, bound.id)
    if (
        not limit
        or bound.assignment_state != "active"
        or not bound.session_available
        or limit.work_item_id != item.id
        or limit.id != bound.run_limit_ref
    ):
        raise conflict(
            "run_limit_unverified", "Verify the original workspace Run before detaching."
        )
    if (
        bound.run_development != item.development_id
        or bound.session_id != item.session_id
        or bound.generation != bound.assigned_generation
        or bound.run_digest != bound.assigned_digest
    ):
        raise conflict(
            "execution_needs_review",
            "The original execution identity no longer matches the work item.",
        )
    effective = narrower_permission(limit.permission_level, session_level)
    if effective != limit.permission_level:
        limit.permission_epoch += 1
    limit.permission_level = effective
    if limit.authorized_permission is not None:
        limit.authorized_permission = limit.permission_level
    if bound.limit_ref != limit.id or bound.saved_limit != limit.model_dump(mode="json"):
        live = run_record(await run_row(tx.connection, bound.id))
        frozen = await save_run(
            tx, live.model_copy(update={"execution_limit": limit, "execution_limit_ref": limit.id})
        )
        await run_event(
            tx, frozen, "run.status", {"status": frozen.status, "version": frozen.version}
        )
    await tx.connection.execute(
        update(assignments)
        .where(assignments.c.id == bound.binding)
        .values(
            status="detached",
            version=assignments.c.version + 1,
            updated_at=now,
        )
    )


async def pending_controls(
    tx: Transaction, item: RowMapping, action: TaskControl, now: str
) -> None:
    t = transitions.c
    owned = and_(
        t.objective_id == item.objective_id, t.scope_kind == "work_item", t.scope_id == item.id
    )
    await tx.connection.execute(
        update(transitions)
        .where(owned, t.action.in_((CONTINUE, RESTART)), t.status.in_(("pending", "held")))
        .values(
            status="cancelled", reason="work_item_" + action, updated_at=now, version=t.version + 1
        )
    )
    if action != "resume":
        await tx.connection.execute(
            update(transitions)
            .where(
                owned,
                t.action == "dispatch",
                t.status == "leased",
            )
            .values(
                status="released",
                reason="work_item_" + action,
                lease_token=None,
                updated_at=now,
                version=t.version + 1,
            )
        )
    followups = and_(
        owned, t.action.in_(("revalidate_delivery", "settle_delivery", "deliver_input"))
    )
    if action == "resume":
        selection = and_(
            t.status == "held", t.reason == "work_item_pause", t.input_revision == item.revision
        )
        state, reason = "pending", None
    elif action == "pause":
        selection = t.status == "pending"
        state, reason = "held", "work_item_pause"
    else:
        selection = t.status.in_(("pending", "held", "leased"))
        state, reason = "cancelled", "work_item_" + action
    await tx.connection.execute(
        update(inputs)
        .where(
            inputs.c.work_item_id == item.id,
            inputs.c.id.in_(select(t.cause_ref).where(followups, selection)),
            inputs.c.delivery_state.in_(("pending", "held", "delivering")),
        )
        .values(delivery_state=state)
    )
    await tx.connection.execute(
        update(transitions)
        .where(followups, selection)
        .values(
            status=state,
            reason=reason,
            lease_token=None,
            updated_at=now,
            version=t.version + 1,
        )
    )
    if action == "resume":
        await tx.connection.execute(
            update(transitions)
            .where(
                owned,
                t.action == "deliver_input",
                t.input_revision == item.revision,
                t.status.in_(("pending", "held")),
            )
            .values(expected_version=item.control_epoch + 1)
        )


async def controlled_item(
    tx: Transaction, identity: str, objective_id: str | None, version: int
) -> RowMapping:
    w, g = work_items.c, objectives.c
    query = (
        select(
            work_items,
            g.intent.label("parent_intent"),
            g.closure.label("parent_closure"),
            task_plan_revision().label("revision"),
            task_requires_review().label("review_required"),
            workspaces.c.archived_at.label("archived"),
            workspaces.c.deleted_at.label("deleted"),
        )
        .select_from(
            work_items.join(objectives, g.id == w.objective_id).join(
                workspaces, workspaces.c.id == w.workspace_id
            )
        )
        .where(w.id == identity)
    )
    if objective_id:
        query = query.where(g.id == objective_id)
    item = (await tx.connection.execute(query)).mappings().one_or_none()
    if not item:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination work item not found.", 404)
    if version != item.version:
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT,
            "The work item changed.",
            412,
            details={"expected_version": version, "current_version": item.version},
        )
    return item


async def set_task_priority(
    database: Database, identity: str, body: HyperTaskPriorityPatch, key: str, version: int
) -> MutationResult:
    async def change(tx: Transaction) -> MutationResult:
        item = await controlled_item(tx, identity, body.objective_id, version)
        t = transitions.c
        if (
            item.management_state != "managed"
            or item.intent != "active"
            or item.closure != "open"
            or item.parent_closure == "completed"
            or item.session_id is not None
            or item.dispatch_state not in ("ready", "waiting_dependency")
            or await tx.connection.scalar(
                select(t.id)
                .where(
                    t.scope_id == identity,
                    t.scope_kind == "work_item",
                    t.input_revision == item.input_revision,
                    t.action == "dispatch",
                    t.status == "leased",
                )
                .limit(1)
            )
        ):
            raise conflict("work_item_not_queued", "Only a pending work item can change priority.")
        await validate_resume(tx, item, None)
        urgent = body.priority == "urgent"
        new_version = version
        if (item.priority > 0) != urgent:
            now = utc_now().isoformat()
            new_version = await tx.update_versioned(
                work_items, identity, version, {"priority": int(urgent), "updated_at": now}
            )
            goal_version = await tx.connection.scalar(
                update(objectives)
                .where(objectives.c.id == body.objective_id)
                .values(version=objectives.c.version + 1, updated_at=now)
                .returning(objectives.c.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": body.objective_id, "version": goal_version},
                )
            )
            tx.may_unblock_runs = True
        receipt = HyperTaskPriorityReceipt(
            objective_id=body.objective_id,
            task_id=identity,
            priority=body.priority,
            version=new_version,
        )
        return MutationResult(
            status_code=200,
            body=receipt.model_dump(mode="json"),
            headers={"ETag": f'"{new_version}"'},
        )

    return await database.mutate(
        "PATCH",
        f"/api/v1/hyperagent/tasks/{identity}/priority",
        key,
        body.model_dump(mode="json"),
        change,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=body.database_epoch,
    )


async def control_task(
    database: Database,
    identity: str,
    action: TaskControl,
    body: HyperTaskControlRequest,
    key: str,
    version: int,
) -> MutationResult:
    async def change(tx: Transaction) -> MutationResult:
        conn = tx.connection
        w, g, a = work_items.c, objectives.c, assignments.c
        item = await controlled_item(tx, identity, body.objective_id, version)
        bound = None
        if item.session_id:
            bound = (
                (
                    await conn.execute(
                        select(
                            runs.c.id,
                            runs.c.status,
                            runs.c.session_id,
                            runs.c.generation,
                            runs.c.snapshot_json["development_id"]
                            .as_string()
                            .label("run_development"),
                            runs.c.snapshot_json["config_digest"].as_string().label("run_digest"),
                            runs.c.snapshot_json["execution_limit"].label("saved_limit"),
                            runs.c.snapshot_json["execution_limit_ref"]
                            .as_string()
                            .label("limit_ref"),
                            a.id.label("binding"),
                            a.status.label("assignment_state"),
                            a.generation.label("assigned_generation"),
                            a.config_digest.label("assigned_digest"),
                            a.run_limit_ref,
                            and_(
                                sessions.c.deleted_at.is_(None),
                                sessions.c.archived_at.is_(None),
                                sessions.c.id == w.session_id,
                                sessions.c.workspace_id == w.workspace_id,
                            ).label("session_available"),
                        )
                        .select_from(
                            assignments.join(work_items, w.id == a.work_item_id)
                            .join(runs, runs.c.id == a.run_id)
                            .join(sessions, sessions.c.id == runs.c.session_id)
                        )
                        .where(
                            a.work_item_id == identity,
                            a.status.in_(("active", "detached", "review_required")),
                        )
                        .order_by(a.created_at.desc(), a.id.desc())
                        .limit(1)
                    )
                )
                .mappings()
                .first()
            )
        if body.session_id and (
            not bound or item.session_id != body.session_id or bound.id != body.run_id
        ):
            raise conflict(
                "execution_scope_changed", "The selected Run is not the bound workspace execution."
            )
        if action == "resume":
            await require_activation(conn)
        if action == "resume" and item.review_required:
            raise conflict(
                "recovery_review_required",
                "Review the restored objective before continuing this work item.",
            )
        if item.management_state != "managed" and not (
            action == "detach" and item.management_state == "detached"
        ):
            raise conflict("work_item_not_managed", "This work item is no longer managed.")
        if action in {"pause", "detach"} and (
            item.intent == "stopped" or item.parent_intent == "stopped" or item.review_required
        ):
            raise conflict(
                "parent_control_changed",
                "A stop or recovery decision already fences this work item.",
            )
        desired = {"pause": "paused", "stop": "stopped", "resume": "active", "detach": item.intent}[
            action
        ]
        management: TaskManagement = "detached" if action == "detach" else item.management_state
        # Older deliveries recorded this state on the parent only. Capture their other
        # deferred work before an explicit command can reopen the goal.
        legacy_deferred = (
            item.parent_closure == "completed"
            and item.input_revision == item.revision
            and not item.session_id
            and item.dispatch_state in QUEUE_STATES
        )
        start_deferred = action == "resume" and (item.dispatch_state == DEFERRED or legacy_deferred)
        changed = start_deferred or item.intent != desired or item.management_state != management
        if (
            not changed
            and action == "resume"
            and bound
            and bound.status in {"failed", "cancelled", "paused"}
        ):
            t = transitions.c
            changed = not await conn.scalar(
                select(t.id)
                .where(
                    t.scope_kind == "work_item",
                    t.scope_id == identity,
                    t.action == CONTINUE,
                    t.status == "pending",
                )
                .limit(1)
            )
        next_version, epoch = item.version, item.control_epoch
        if changed:
            now = utc_now().isoformat()
            if action == "resume":
                await validate_resume(tx, item, bound)
            if item.parent_closure == "completed":
                await retain_deferred_tasks(conn, item.objective_id, now, except_task=identity)
            if action == "detach" and item.session_id:
                if not bound:
                    raise conflict(
                        "run_limit_unverified", "The bound workspace execution needs review."
                    )
                await detach_execution(tx, item, bound, now)
                await retain_detached_run(
                    tx,
                    bound.id,
                    identity,
                    item.objective_id,
                    version,
                    item.input_revision,
                    body.database_epoch,
                    now,
                )
            await pending_controls(tx, item, action, now)
            epoch += 1
            next_version = await tx.update_versioned(
                work_items,
                identity,
                version,
                {
                    "management_state": management,
                    "intent": desired,
                    "control_epoch": epoch,
                    "updated_at": now,
                    **(readiness_values(now) if start_deferred else {}),
                    **(
                        {"dispatch_state": DEFERRED, "ready_since": None}
                        if legacy_deferred and not start_deferred
                        else {}
                    ),
                },
            )
            if start_deferred:
                await activate_deferred(
                    conn, item.objective_id, item.input_revision, now, [identity]
                )
            if bound and action == "resume":
                if bound.status in {"failed", "cancelled", "paused"}:
                    await request_checkpoint(
                        tx,
                        identity,
                        item.objective_id,
                        body.database_epoch,
                        item.input_revision,
                        now,
                    )
                else:
                    _, limit = await read_run_access(conn, item.session_id, bound.id)
                    if (
                        not limit
                        or limit.work_item_id != identity
                        or limit.id != bound.run_limit_ref
                    ):
                        raise conflict(
                            "run_limit_unverified",
                            "The original execution permission needs review.",
                        )
            settlement = None
            if bound:
                if action == "pause" and bound.status == "queued":
                    settlement = "release_dispatch_slot"
                elif action == "resume" and bound.status == "succeeded":
                    settlement = "settle_delivery"
            if (
                action in ("stop", "detach")
                and (not bound or action == "detach")
                or action != "resume"
                and bound
                and bound.status in TERMINAL_STATUSES
            ):
                if await conn.scalar(select(has_optional(item.objective_id))):
                    # A stopped queue entry or detached checkpoint may never emit a terminal event.
                    settlement = RECHECK_COMPLETION
            if settlement:
                release = settlement == "release_dispatch_slot"
                subject = bound.id if bound else content_digest([body.database_epoch, key])
                statement = sqlite_insert(transitions).values(
                    id=new_id("hcontrol"),
                    objective_id=item.objective_id,
                    scope_kind="run" if release else "work_item",
                    scope_id=subject if release else identity,
                    cause_ref=identity if release else subject,
                    expected_version=next_version,
                    input_revision=item.input_revision,
                    database_epoch=body.database_epoch,
                    action=settlement,
                    status="accepted" if release else "pending",
                    created_at=now,
                    updated_at=now,
                )
                await conn.execute(
                    statement.on_conflict_do_nothing()
                    if release
                    else statement.on_conflict_do_update(
                        index_elements=[
                            "scope_kind",
                            "scope_id",
                            "cause_ref",
                            "action",
                            "input_revision",
                        ],
                        set_={
                            "status": "pending",
                            "updated_at": now,
                            "expected_version": next_version,
                            "version": transitions.c.version + 1,
                            "reason": None,
                        },
                    )
                )
            await conn.execute(
                insert(transitions).values(
                    id=new_id("hcontrol"),
                    objective_id=item.objective_id,
                    scope_kind="work_item",
                    scope_id=identity,
                    cause_ref=content_digest([body.database_epoch, key]),
                    expected_version=version,
                    input_revision=item.input_revision,
                    database_epoch=body.database_epoch,
                    action=action,
                    reason=START_DEFERRED if start_deferred else None,
                    status="accepted",
                    created_at=now,
                    updated_at=now,
                )
            )
            goal_version = await conn.scalar(
                update(objectives)
                .where(g.id == item.objective_id)
                .values(
                    # Closing the parent already checked every required workspace. Restricting
                    # an unstarted extra cannot invalidate that delivery or admit its siblings.
                    closure=g.closure if not item.session_id and action != "resume" else "open",
                    requirements_revision=g.requirements_revision + int(start_deferred),
                    version=g.version + 1,
                    updated_at=now,
                )
                .returning(g.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={
                        "objective_id": item.objective_id,
                        "version": goal_version,
                    },
                )
            )
            if action in {"stop", "detach"} and settlement != RECHECK_COMPLETION:
                await publish_execution_summary(tx, item.objective_id)
            tx.may_unblock_runs = True
        receipt = HyperTaskControlReceipt(
            objective_id=item.objective_id,
            task_id=identity,
            management_state=management,
            intent=desired,
            control_epoch=epoch,
            version=next_version,
        )
        return MutationResult(
            status_code=202,
            body=receipt.model_dump(mode="json"),
            headers={"ETag": f'"{next_version}"'},
        )

    return await database.mutate(
        "POST",
        f"/api/v1/hyperagent/tasks/{identity}/{action}",
        key,
        body.model_dump(mode="json"),
        change,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=body.database_epoch,
    )
