"""Indexed, read-only task queue with control, workspace and planning revision fences."""

from functools import lru_cache
from typing import Any

from pydantic import JsonValue
from sqlalchemy import and_, case, false, func, literal, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, Select

from zeekagent.adapters.storage.internal.persistence.browser_reports import latest_screenshot_report
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_visibility import (
    goals_in_chat,
    require_visible_chat,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch_candidates import (
    ready_candidate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_activity import (
    activity,
    dispatch_lease,
    with_execution,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    execution_report,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_settings import RESTART
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_source import file_source
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    unmet_prerequisite,
    valid_grants,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.instruction_history import (
    instruction_page,
    instruction_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.joint_evidence import attempts_page
from zeekagent.adapters.storage.internal.persistence.hyperagent.prerequisite_reads import (
    recipient_has_read,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_settings import (
    receiver_ceiling,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    latest_progress_report,
    task_reports,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import seats
from zeekagent.adapters.storage.internal.persistence.hyperagent.session_destinations import (
    effective_ceiling,
    waiting_item,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    dispatch_allowed,
    selection,
    workspace_intake_paused,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    requirements,
    setting_changes,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_continuations import CONTINUE
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import node_at
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_access
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_handoffs import HyperHandoffFileSource, HyperHandoffReference
from zeekagent.domain.hyper_inquiries import HyperLatestProgressReport, HyperWorkspaceReportPage
from zeekagent.domain.hyper_joint import HyperJointAttemptPage
from zeekagent.domain.hyper_tasks import (
    HyperInstructionPage,
    HyperInstructionSource,
    HyperPrerequisite,
    HyperPrerequisitePage,
    HyperTaskActivity,
    HyperTaskControlRequest,
    HyperTaskDetail,
    HyperTaskPage,
    HyperTaskPriorityPatch,
    HyperTaskState,
    HyperTaskSummary,
    TaskControl,
)
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import canonical_json
from zeekagent.domain.tool_permissions import narrower_permission

NEEDS_INPUT_ACTIVITIES: tuple[HyperTaskActivity, ...] = (
    "waiting_input",
    "waiting_approval",
    "dispatch_blocked",
    "review_required",
    "workspace_unavailable",
    "session_unavailable",
    "execution_failed",
)


def dependency_revision() -> ColumnElement[Any]:
    return (
        select(func.max(transitions.c.expected_version))
        .where(
            transitions.c.scope_kind == "work_item",
            transitions.c.scope_id == work_items.c.id,
            transitions.c.input_revision == work_items.c.input_revision,
            transitions.c.action == "revise_dependencies",
            transitions.c.status == "accepted",
        )
        .correlate(work_items)
        .scalar_subquery()
    )


def missing() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination work item not found.", 404)


def has_prerequisites(objective_id: str | None) -> ColumnElement[bool]:
    # A negative probe must not walk a large ready queue. The plan also includes edges
    # whose producer has not yet been bound to a workspace or materialized as a dependency.
    query = select(plan_edges.c.id)
    if objective_id is not None:
        query = query.where(plan_edges.c.objective_id == objective_id)
    return query.exists()


def task_state(check_files: bool = False) -> ColumnElement[str]:
    dispatch: ColumnElement[str] = work_items.c.dispatch_state
    if check_files:
        dispatch = case(
            (
                and_(
                    dispatch == "ready",
                    unmet_prerequisite(plan_outcomes.alias(), plan_edges, work_items),
                ),
                "waiting_dependency",
            ),
            else_=dispatch,
        )
    return case(
        (work_items.c.management_state == "detached", "detached"),
        ((objectives.c.intent == "stopped") | (work_items.c.intent == "stopped"), "stopped"),
        (task_requires_review(), "review_required"),
        ((objectives.c.intent == "paused") | (work_items.c.intent == "paused"), "paused"),
        (
            workspaces.c.archived_at.is_not(None) | workspaces.c.deleted_at.is_not(None),
            "workspace_unavailable",
        ),
        (~current_task_plan(), "awaiting_plan"),
        (
            (objectives.c.closure == "completed") & work_items.c.session_id.is_(None),
            "optional_deferred",
        ),
        (
            and_(
                work_items.c.session_id.is_(None),
                work_items.c.dispatch_state == "ready",
                workspace_intake_paused(work_items.c.workspace_id),
            ),
            "workspace_dispatch_paused",
        ),
        (plan_outcomes.c.requirement_id.is_(None), "registered"),
        ((dispatch == "ready") & waiting_item(), "waiting_session"),
        else_=dispatch,
    )


@lru_cache(maxsize=64)
def task_rows(
    *,
    details: bool = False,
    check_files: bool = False,
    full: bool = False,
    dispatch_enabled: bool = False,
    recovering: bool = False,
    unbound_ready: bool = False,
) -> Select[tuple[Any, ...]]:
    # Only immutable SQL shapes are shared. IDs, cursor positions, permissions and rows
    # are resolved by the caller in its current database snapshot.
    candidate = ready_candidate(recovering=recovering) if full and dispatch_enabled else None
    node = and_(
        plan_outcomes.c.objective_id == work_items.c.objective_id,
        plan_outcomes.c.input_revision == work_items.c.input_revision,
        plan_outcomes.c.requirement_id == work_items.c.goal_ref,
    )
    sources = (
        work_items.join(objectives, objectives.c.id == work_items.c.objective_id)
        .join(workspaces, workspaces.c.id == work_items.c.workspace_id)
        .join(
            requirements,
            and_(
                requirements.c.id == work_items.c.goal_ref,
                requirements.c.objective_id == work_items.c.objective_id,
            ),
        )
        .outerjoin(plan_outcomes, node)
    )
    count = (
        select(func.count())
        .select_from(plan_edges)
        .where(node_at(plan_outcomes, "downstream_index"))
        .correlate(plan_outcomes)
        .scalar_subquery()
    )
    state = task_state(check_files)
    statement = select(
        work_items.c.id,
        work_items.c.objective_id,
        work_items.c.workspace_id,
        workspaces.c.display_name.label("workspace_name"),
        requirements.c.expected_outcome.label("outcome"),
        work_items.c.input_revision,
        case((work_items.c.priority > 0, "urgent"), else_="normal").label("priority"),
        state.label("state"),
        (
            literal("ready") if unbound_ready else activity(state, full=full, candidate=candidate)
        ).label("activity"),
        case((state == "ready", work_items.c.ready_since)).label("ready_since"),
        work_items.c.created_at,
        count.label("dependency_count"),
        work_items.c.version,
    )
    if unbound_ready:
        # Before session binding, the only overrides of ready activity are workspace
        # preparation and waiting for a slot. Use the same lease and capacity gates.
        ready = statement.select_from(sources).where(state == "ready", ~dispatch_lease())
        return ready.where(~candidate) if candidate is not None else ready
    if details:
        targets = target_resolutions
        sources = sources.outerjoin(
            targets,
            and_(
                targets.c.objective_id == plan_outcomes.c.objective_id,
                targets.c.input_revision == plan_outcomes.c.input_revision,
                targets.c.proposal_index == plan_outcomes.c.proposal_index,
            ),
        )
        source_id = func.coalesce(targets.c.source_input_id, requirements.c.source_input_id)
        opted_in = dispatch_allowed()
        issued = (
            select(mandates.c.id)
            .where(mandates.c.id == "mandate:" + source_id)
            .correlate_except(mandates)
            .exists()
        )
        failure = (
            select(transitions.c.reason)
            .where(
                transitions.c.scope_id == work_items.c.id,
                transitions.c.input_revision == work_items.c.input_revision,
                ((transitions.c.action == "dispatch") & (transitions.c.status == "blocked"))
                | (
                    transitions.c.action.in_(("revalidate_delivery", CONTINUE, RESTART))
                    & (transitions.c.status == "held")
                ),
            )
            .order_by(transitions.c.updated_at.desc(), transitions.c.id.desc())
            .limit(1)
            .scalar_subquery()
        )
        statement = statement.add_columns(
            dependency_revision().label("dependency_revision"),
            effective_ceiling(
                select(receiver_ceiling(work_items.c.id))
                .where(
                    mandates.c.id == "mandate:" + source_id,
                    mandates.c.objective_id == work_items.c.objective_id,
                    mandates.c.status == "active",
                )
                .correlate_except(mandates)
                .scalar_subquery()
            ).label("permission_ceiling"),
            select(transitions.c.status)
            .where(
                transitions.c.scope_kind == "work_item",
                transitions.c.scope_id == work_items.c.id,
                transitions.c.action == RESTART,
                transitions.c.expected_version == work_items.c.settings_revision,
                transitions.c.status.in_(("pending", "held")),
            )
            .order_by(transitions.c.created_at.desc())
            .limit(1)
            .scalar_subquery()
            .label("model_change_status"),
            work_items.c.settings_revision,
            objectives.c.control_epoch.label("objective_control_epoch"),
            case(
                (
                    (work_items.c.settings_revision > 1)
                    & select(setting_changes.c.id)
                    .where(
                        setting_changes.c.work_item_id == work_items.c.id,
                        setting_changes.c.settings_revision == work_items.c.settings_revision,
                    )
                    .exists(),
                    "work_item",
                ),
                else_="original_instruction",
            ).label("settings_source"),
            work_items.c.intent,
            objectives.c.intent.label("objective_intent"),
            work_items.c.management_state,
            work_items.c.control_epoch,
            runs.c.id.label("run_id"),
            func.coalesce(
                failure,
                case(
                    (
                        and_(state == "dispatch_blocked", targets.c.basis == "native_run"),
                        select(transitions.c.reason)
                        .where(
                            transitions.c.id == "adopt:" + work_items.c.id,
                            transitions.c.status == "pending",
                        )
                        .correlate(work_items)
                        .scalar_subquery(),
                    )
                ),
                case((and_(state == "ready", opted_in, ~issued), "source_dispatch_not_authorized")),
            ).label("dispatch_reason"),
            source_id.label("source_input_id"),
            requirements.c.id.label("requirement_id"),
            work_items.c.execution_settings.label("requested_settings"),
            sessions.c.id.label("session_id"),
            work_items.c.development_id,
            work_items.c.closure,
        )
    return statement.select_from(with_execution(sources))


class WorkItemQueue:
    async def latest_progress(self, objective: str) -> HyperLatestProgressReport:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await latest_progress_report(connection, objective)

    async def handoff_source(
        self, task_id: str, objective_id: str, handoff_id: str
    ) -> HyperHandoffFileSource:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await file_source(connection, task_id, objective_id, handoff_id)

    async def reports(
        self,
        task_id: str,
        limit: int,
        cursor: str | None,
        objective_id: str | None,
        report_id: str | None,
    ) -> HyperWorkspaceReportPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await task_reports(connection, task_id, limit, cursor, objective_id, report_id)

    def __init__(self, database: Database, shared_limit: int) -> None:
        self.database, self.shared_limit = database, shared_limit

    async def visible_rows(
        self,
        conn: AsyncConnection,
        *,
        details: bool,
        check_files: bool,
        unbound_ready: bool = False,
    ) -> Select[tuple[Any, ...]]:
        settings, _ = await selection(conn)
        managed, foreground = await seats(conn)
        full = (
            managed >= settings.max_active_work_items or managed + foreground >= self.shared_limit
        )
        progress = self.database.startup_recovery
        return task_rows(
            details=details,
            check_files=check_files,
            full=full,
            dispatch_enabled=settings.can_dispatch,
            recovering=bool(progress and progress.remaining),
            unbound_ready=unbound_ready,
        )

    async def set_priority(
        self, task_id: str, body: HyperTaskPriorityPatch, key: str, version: int
    ) -> MutationResult:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.task_controls import (
            set_task_priority,
        )

        return await set_task_priority(self.database, task_id, body, key, version)

    async def control(
        self,
        task_id: str,
        action: TaskControl,
        body: HyperTaskControlRequest,
        key: str,
        version: int,
    ) -> MutationResult:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.task_controls import (
            control_task,
        )

        return await control_task(self.database, task_id, action, body, key, version)

    async def page(
        self,
        objective_id: str | None,
        workspace_id: str | None,
        state: HyperTaskState | None,
        limit: int,
        cursor: str | None,
        activity_filter: HyperTaskActivity | None = None,
        task_ids: list[str] | None = None,
        conversation_id: str | None = None,
        needs_input: bool = False,
    ) -> HyperTaskPage:
        filters: list[JsonValue] = [objective_id, workspace_id, state]
        if activity_filter is not None:
            filters.append(activity_filter)
        if task_ids is not None:
            filters.append({"task_ids": [*sorted(set(task_ids))]})
        if needs_input:
            filters.append({"needs_input": True})
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            if conversation_id is not None:
                await require_visible_chat(connection, conversation_id)
                filters.append({"conversation_id": conversation_id})
            scope = await DirectoryCursor.for_query(
                connection,
                "hyper_tasks",
                canonical_json(filters),
            )
            order: tuple[ColumnElement[Any], ...] = (work_items.c.id,)
            if conversation_id is None:
                criteria = [work_items.c.id > scope.after(cursor)]
            else:
                criteria = [work_items.c.objective_id.in_(goals_in_chat(conversation_id))]
                order = (work_items.c.created_at.desc(), work_items.c.id.desc())
                if cursor:
                    stamp, identity = scope.after(cursor).split("|", 1)
                    criteria.append(
                        tuple_(work_items.c.created_at, work_items.c.id) < (stamp, identity)
                    )
            if task_ids is not None:
                criteria.append(work_items.c.id.in_(task_ids))
            if objective_id is not None:
                criteria.append(work_items.c.objective_id == objective_id)
            if workspace_id is not None:
                criteria.append(work_items.c.workspace_id == workspace_id)
            unbound = (
                ~select(work_items.c.session_id)
                .where(
                    work_items.c.objective_id == objective_id, work_items.c.session_id.is_not(None)
                )
                .exists()
                if objective_id is not None and activity_filter == "ready"
                else false()
            )
            check_files, unbound_ready = (
                await connection.execute(select(has_prerequisites(objective_id), unbound))
            ).one()
            visible = await self.visible_rows(
                connection, details=False, check_files=check_files, unbound_ready=unbound_ready
            )
            statement = visible.where(*criteria)
            if state == "ready" or activity_filter == "ready":
                statement = statement.where(work_items.c.dispatch_state == "ready")
            elif state == "waiting_dependency" or activity_filter == "waiting_dependency":
                statement = statement.where(
                    work_items.c.dispatch_state.in_(("ready", "waiting_dependency"))
                )
            if state is not None:
                statement = statement.where(visible.selected_columns.state == state)
            if needs_input:
                statement = statement.where(
                    visible.selected_columns.activity.in_(NEEDS_INPUT_ACTIVITIES)
                )
            if activity_filter is not None and not unbound_ready:
                if activity_filter == "waiting_capacity":
                    statement = statement.where(
                        or_(work_items.c.dispatch_state == "ready", runs.c.status == "queued")
                    )
                statement = statement.where(visible.selected_columns.activity == activity_filter)
            rows = (
                (await connection.execute(statement.order_by(*order).limit(limit + 1)))
                .mappings()
                .all()
            )
        next_cursor = None
        if len(rows) > limit:
            last = rows[limit - 1]
            edge = last.id if conversation_id is None else f"{last.created_at}|{last.id}"
            next_cursor = scope.encode(edge)
        return HyperTaskPage(
            items=[HyperTaskSummary.model_validate(r) for r in rows[:limit]],
            next_cursor=next_cursor,
        )

    async def instructions(
        self,
        task_id: str,
        objective_id: str | None,
        limit: int,
        cursor: str | None,
        *,
        include_replies: bool = False,
    ) -> HyperInstructionPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await instruction_page(
                connection, task_id, objective_id, limit, cursor, include_replies=include_replies
            )

    async def instruction_source(
        self, session: str, message: str, version: int, digest: str
    ) -> HyperInstructionSource:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await instruction_source(connection, session, message, version, digest)

    async def get(self, task_id: str, objective_id: str | None) -> HyperTaskDetail:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            criteria = [work_items.c.id == task_id]
            if objective_id is not None:
                criteria.append(work_items.c.objective_id == objective_id)
            check_files = (
                await connection.execute(select(has_prerequisites(objective_id)))
            ).scalar_one()
            visible = await self.visible_rows(connection, details=True, check_files=check_files)
            stmt = visible.where(*criteria)
            row = (await connection.execute(stmt)).mappings().one_or_none()
            if row is None:
                raise missing()
            detail = HyperTaskDetail.model_validate(row)
            if detail.run_id is not None and detail.session_id is not None:
                frozen = (
                    await connection.execute(
                        select(
                            config_snapshots.c.snapshot_json["model_ref"].as_string(),
                            config_snapshots.c.snapshot_json["model_binding"]["profile"][
                                "reasoning_effort"
                            ].as_string(),
                        )
                        .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
                        .where(runs.c.id == detail.run_id)
                    )
                ).one_or_none()
                if frozen:
                    detail.current_model_ref, detail.current_reasoning_effort = frozen
                try:
                    session_permission, ceiling = await read_run_access(
                        connection, detail.session_id, detail.run_id
                    )
                    if ceiling:
                        detail.run_permission = narrower_permission(
                            session_permission, ceiling.permission_level
                        )
                except ServiceError as error:
                    if error.code != ErrorCode.PERMISSION_DENIED:
                        raise
                detail.execution = await execution_report(connection, detail)
                if detail.execution:
                    detail.browser_report = await latest_screenshot_report(
                        connection, detail.session_id, detail.run_id, detail.execution.generation
                    )
            return detail

    async def joint_attempts(
        self, task_id: str, objective_id: str | None, limit: int, cursor: str | None
    ) -> HyperJointAttemptPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await attempts_page(connection, task_id, objective_id, limit, cursor)

    async def prerequisites(
        self, task_id: str, objective_id: str | None, limit: int, cursor: str | None
    ) -> HyperPrerequisitePage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            task = (
                await connection.execute(
                    select(
                        work_items.c.objective_id,
                        work_items.c.input_revision,
                        work_items.c.goal_ref,
                        dependency_revision().label("graph_revision"),
                    ).where(work_items.c.id == task_id)
                )
            ).one_or_none()
            if task is None or (objective_id is not None and task.objective_id != objective_id):
                raise missing()
            revisions: list[JsonValue] = [task_id, task.input_revision]
            if task.graph_revision:
                revisions.append(task.graph_revision)
            scope = await DirectoryCursor.for_query(
                connection, "hyper_prerequisites", canonical_json(revisions)
            )
            upstream = target_resolutions.alias("producer")
            rows = (
                (
                    await connection.execute(
                        select(
                            plan_edges.c.id,
                            upstream.c.outcome.label("upstream_outcome"),
                            upstream.c.work_item_id.label("upstream_task_id"),
                            plan_edges.c.required_result,
                            dependencies.c.result_ref,
                            case(
                                (upstream.c.work_item_id.is_(None), "awaiting_workspace"),
                                (dependencies.c.result_ref.is_not(None), "review_required"),
                                else_="awaiting_delivery",
                            ).label("state"),
                        )
                        .select_from(
                            plan_outcomes.join(
                                plan_edges, node_at(plan_outcomes, "downstream_index")
                            )
                            .join(upstream, node_at(upstream, "upstream_index"))
                            .outerjoin(
                                dependencies,
                                dependencies.c.id == plan_edges.c.dependency_id,
                            )
                        )
                        .where(
                            plan_outcomes.c.objective_id == task.objective_id,
                            plan_outcomes.c.input_revision == task.input_revision,
                            plan_outcomes.c.requirement_id == task.goal_ref,
                            plan_edges.c.id > scope.after(cursor),
                        )
                        .order_by(plan_edges.c.id)
                        .limit(limit + 1)
                    )
                )
                .mappings()
                .all()
            )
            references = [r.result_ref for r in rows[:limit] if r.result_ref]
            current = {}
            if references:
                grants = await connection.execute(
                    select(
                        valid_grants,
                        recipient_has_read(task_id, valid_grants.c.id).label("read_by_recipient"),
                    ).where(
                        valid_grants.c.id.in_(references),
                        valid_grants.c.recipient_item_id == task_id,
                    )
                )
                current = {r.id: r for r in grants}
        items = []
        for row in rows[:limit]:
            edge = HyperPrerequisite(
                id=row.id,
                upstream_outcome=row.upstream_outcome,
                upstream_task_id=row.upstream_task_id,
                required_result=row.required_result,
                state=row.state,
            )
            grant = current.get(row.result_ref)
            if grant:
                edge.state = "read" if grant.read_by_recipient else "available"
                edge.handoff = HyperHandoffReference(
                    id=grant.id,
                    path=grant.path,
                    digest=grant.digest,
                    publication_version=grant.publication_version,
                )
            items.append(edge)
        return HyperPrerequisitePage(
            items=items,
            next_cursor=scope.encode(rows[limit - 1]["id"]) if len(rows) > limit else None,
        )
