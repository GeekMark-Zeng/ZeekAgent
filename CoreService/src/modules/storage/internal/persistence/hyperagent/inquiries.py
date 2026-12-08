"""Capture user-visible progress without changing plan revisions or acquiring execution capacity."""

from collections.abc import Sequence

from sqlalchemy import JSON, case, func, insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_inquiries import (
    HyperDependencyChange,
    HyperInquiryReceipt,
    HyperProgressHighlight,
    HyperProgressSnapshot,
    HyperReportReference,
    HyperReviewAdvice,
    InquiryKind,
)
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_profile_commands import HyperProfileEdit
from zeekagent.domain.hyper_reporting import ReportPassage, report_passages
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.storage.internal.persistence.hyperagent.completion import current_completion
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_activity import (
    received_reply,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_reporting import (
    record_local_reporting,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import latest_input
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.modules.storage.internal.persistence.hyperagent.review_materials import (
    review_materials,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_requirements import (
    unassigned_required,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    inquiries,
    objectives,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.task_queue import WorkItemQueue
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def progress_snapshot(
    conn: AsyncConnection, goal: str, queue: WorkItemQueue
) -> HyperProgressSnapshot:
    g = objectives.c
    row = (
        await conn.execute(
            select(
                g.input_revision,
                g.intent,
                g.closure,
                g.review_required,
                unassigned_required(goal).label("unassigned"),
            ).where(g.id == goal)
        )
    ).one_or_none()
    if row is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    visible = await queue.visible_rows(conn, details=False, check_files=True)
    columns = visible.selected_columns
    tasks = (
        visible.with_only_columns(
            columns.id, columns.workspace_name, columns.outcome, columns.activity
        )
        .where(work_items.c.objective_id == goal)
        .subquery()
    )
    c = tasks.c
    ranked = select(
        tasks,
        func.count().over(partition_by=c.activity).label("total"),
        func.row_number().over(partition_by=c.activity, order_by=c.id).label("position"),
    ).subquery()
    r = ranked.c
    attention = (
        "waiting_approval",
        "waiting_input",
        "dispatch_blocked",
        "execution_failed",
        "review_required",
        "workspace_unavailable",
        "session_unavailable",
    )
    priority = case(
        (r.activity.in_(attention), 0), (r.activity == "execution_finished", 2), else_=1
    )
    states = (
        (
            await conn.execute(
                select(ranked).where(r.position <= 3).order_by(priority, r.position, r.id)
            )
        )
        .mappings()
        .all()
    )
    completion = await current_completion(conn, goal) if row.closure == "completed" else None
    return HyperProgressSnapshot(
        captured_at=utc_now(),
        plan_revision=row.input_revision,
        intent=row.intent,
        closure="completed" if completion else "open",
        review_required=row.review_required,
        unassigned_required=row.unassigned,
        activities={item.activity: item.total for item in states},
        highlights=[
            HyperProgressHighlight(
                task_id=item.id,
                workspace_name=item.workspace_name,
                outcome=item.outcome,
                activity=item.activity,
            )
            for item in states[:3]
        ]
        if not row.review_required
        else [],
        delivery_id=completion.id if completion else None,
        delivery_revision=completion.input_revision if completion else None,
        verified_count=completion.outcome_count if completion else None,
    )


async def record_local_input(
    tx: Transaction,
    goal: str,
    body: HyperInputSubmit,
    key: str,
    state: str,
    edit: HyperProfileEdit | None = None,
    *,
    source_id: str | None = None,
    reporting: list[ReportPassage] | None = None,
) -> tuple[str, int, int]:
    g = objectives.c
    current = (
        await tx.connection.execute(
            select(
                g.version,
                g.control_epoch,
                latest_input(goal, include_inquiries=True).label("last_message"),
            ).where(g.id == goal)
        )
    ).one_or_none()
    if current is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    source, revision = source_id or new_id("hinput"), (current.last_message or 0) + 1
    now = utc_now().isoformat()
    await tx.connection.execute(
        insert(inputs).values(
            id=source,
            objective_id=goal,
            client_request_id=key,
            request_epoch=body.database_epoch,
            accepted_version=current.version,
            input_revision=revision,
            issuer_kind="user",
            issuer_ref="local_user",
            text=body.text,
            content_digest=content_digest(body.text),
            execution_settings=body.execution_settings.model_dump(mode="json")
            if body.execution_settings
            else None,
            control_epoch=current.control_epoch,
            delivery_state=state,
            profile_edit=edit.model_dump(mode="json") if edit else None,
            created_at=now,
        )
    )
    await tx.append_event(
        EventDraft(
            type="hyper.input.changed",
            payload={
                "objective_id": goal,
                "input_id": source,
                "input_revision": revision,
                "version": current.version,
            },
        )
    )
    await record_local_reporting(
        tx.connection,
        goal,
        source,
        revision,
        body,
        report_passages(body.text) if reporting is None else reporting,
        now,
    )
    if state not in ("report_review", "coordination_preference"):
        await received_reply(tx.connection, goal, "reply-" + source, now)
    return source, revision, current.version


async def record_inquiry(
    tx: Transaction,
    goal: str,
    body: HyperInputSubmit,
    key: str,
    kind: InquiryKind,
    snapshot: HyperProgressSnapshot,
) -> tuple[str, int, int]:
    state = "status_report" if kind == "status" else "report_review"
    source, revision, version = await record_local_input(tx, goal, body, key, state)
    await tx.connection.execute(
        insert(inquiries).values(
            id=source,
            input_id=source,
            objective_id=goal,
            kind=kind,
            snapshot=snapshot.model_dump(mode="json"),
            status="recorded" if kind == "status" else "blocked",
            reason=None if kind == "status" else "no_workspace_reports",
        )
    )
    return source, revision, version


async def inquiry_receipts(
    conn: AsyncConnection, goal: str, ids: Sequence[str]
) -> dict[str, HyperInquiryReceipt]:
    if not ids:
        return {}
    rows = (
        (
            await conn.execute(
                select(
                    inquiries,
                    jobs.c.status.label("job_status"),
                    jobs.c.updated_at.label("job_updated_at"),
                    case(
                        (
                            (inquiries.c.status == "answered")
                            & (
                                func.json_type(inquiries.c.model_snapshot, "$.fallbacks") == "array"
                            ),
                            func.json_extract(
                                jobs.c.snapshot_json, "$.result.fallback", type_=JSON
                            ),
                        )
                    ).label("fallback"),
                    objectives.c.review_required,
                    objectives.c.input_revision.label("plan_revision"),
                )
                .join(objectives, objectives.c.id == inquiries.c.objective_id)
                .outerjoin(jobs, jobs.c.id == inquiries.c.job_id)
                .where(inquiries.c.objective_id == goal, inquiries.c.id.in_(ids))
            )
        )
        .mappings()
        .all()
    )
    refs = {
        item["id"]: HyperReportReference.model_validate(item)
        for row in rows
        if row.status == "answered"
        and not row.review_required
        and row.snapshot["plan_revision"] == row.plan_revision
        for item in (row.source_manifest or [])
    }
    visible = {}
    if refs:
        try:
            current = await review_materials(
                conn, goal, rows[0].plan_revision, list(refs.values()), require_all=False
            )
        except ServiceError as error:
            if error.details.get("reason") != "coordination_source_unavailable":
                raise
        else:
            visible = {
                ref.id: (ref, (*current.goal.sources, *fact.sources))
                for ref, fact in current.reports
            }
    rule_ids = {
        key
        for row in rows
        if not row.review_required
        for key in (row.analysis or {}).get("dependency_rules", {})
    }
    active_rules = {}
    if rule_ids:
        current_rules = await conn.execute(
            select(file_rules.c.input_id, file_rules.c.id, file_rules.c.version).where(
                file_rules.c.objective_id == goal,
                file_rules.c.status == "active",
                file_rules.c.id.in_(rule_ids),
            )
        )
        active_rules = {
            (source_id, rule_id): version for source_id, rule_id, version in current_rules
        }
    receipts = {}
    assignment_routes: dict[str, dict[str, str]] = {}
    for r in rows:
        state, reason = r.status, r.reason
        saved = r.analysis or {}
        source = saved.get("assignment_source")
        assignments_visible = not r.review_required
        if source and assignments_visible:
            if source not in assignment_routes:
                assignment_routes[source] = await source_model_routes(conn, "mandate:" + source)
            assignments_visible = bool(
                r.processed_routes
                and r.processed_routes.items() <= assignment_routes[source].items()
            )
        if assignments_visible and saved.get("dependency_rules"):
            assignments_visible = all(
                active_rules.get((source, rule_id)) == version
                for rule_id, version in saved["dependency_rules"].items()
            )
        if r.kind == "review" and r.review_required:
            state, reason = "blocked", "recovery_review_required"
        elif state == "queued" and r.job_status == "running":
            state = "running"
        elif state == "queued" and r.job_status in ("failed", "cancelled", "recovery_required"):
            state, reason = "blocked", "coordination_interrupted"
        routes = [CoordinationRoute(k, v) for k, v in (r.processed_routes or {}).items()]
        current_refs = {
            ref["id"]: visible[ref["id"]][0]
            for ref in (r.source_manifest or [])
            if routes
            and assignments_visible
            and r.snapshot["plan_revision"] == r.plan_revision
            and ref["id"] in visible
            and visible[ref["id"]][0].model_dump(mode="json") == ref
            and all(
                src.policy.permits(route, "coordinate")
                for src in visible[ref["id"]][1]
                for route in routes
            )
        }
        if state == "answered" and (
            not current_refs or len(current_refs) != len(r.source_manifest or [])
        ):
            state, reason = "superseded", "report_sources_changed"
        receipts[r.id] = HyperInquiryReceipt(
            id=r.id,
            kind=r.kind,
            status=state,
            snapshot=r.snapshot,
            reason=reason,
            model_ref=(r.fallback or r.model_snapshot or {}).get("model_ref"),
            fallback=r.fallback,
            responded_at=r.job_updated_at
            if state == "answered" and r.job_status == "succeeded"
            else None,
            analysis=HyperReviewAdvice.model_validate(
                {k: saved[k] for k in HyperReviewAdvice.model_fields}
            )
            if state == "answered"
            else None,
            sources=(r.source_manifest or []) if state == "answered" else [],
            assignments=saved.get("assignments", []) if assignments_visible else [],
            dependency_changes=[
                HyperDependencyChange.model_validate(
                    {**change, "source_report": current_refs.get(change["source_report_id"])}
                )
                for change in saved.get("dependency_changes", [])
            ]
            if assignments_visible
            else [],
        )
    return receipts
