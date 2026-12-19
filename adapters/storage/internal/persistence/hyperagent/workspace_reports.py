"""Only a bound workspace's native main invocation can publish its own coordination report."""

from typing import Any

from sqlalchemy import insert, select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.adapters.storage.internal.persistence.hyperagent.conversation_activity import (
    received_reply,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    original_factual_rollup,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.inquiries import progress_snapshot
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import publish_subject
from zeekagent.adapters.storage.internal.persistence.hyperagent.notification_preferences import (
    read_preferences,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.profile_maintenance import (
    record_activity,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.purpose_review import record_purpose
from zeekagent.adapters.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    live_owner,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.review_jobs import admit_review
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    work_items,
    workspace_reports,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_queue import WorkItemQueue
from zeekagent.adapters.storage.internal.persistence.run_access import read_run_model_routes
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_inquiries import (
    HyperWorkspaceReportInput,
)
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.ports.api.coordinator_models import ModelLookup


async def result_publication_receipt(
    database: Database, run: Run, *, include_candidate: bool = False
) -> dict[str, Any] | None:
    """Read the latest result of this run; expose its candidate only within its granted routes."""
    limit = run.execution_limit
    if limit is None:
        return None
    p = workspace_reports.c
    async with database.engine.connect() as conn:
        await conn.exec_driver_sql("BEGIN")
        row = (
            (
                await conn.execute(
                    current_report_sources()
                    .with_only_columns(
                        p.id,
                        p.version,
                        p.content_digest.label("digest"),
                        p.created_at,
                        p.summary,
                        p.allowed_model_routes,
                    )
                    .where(
                        p.work_item_id == limit.work_item_id,
                        p.run_id == run.id,
                        p.generation == run.generation,
                        assignments.c.run_limit_ref == limit.id,
                        work_items.c.session_id == run.session_id,
                        p.kind == "result",
                    )
                    .order_by(p.created_at.desc(), p.id.desc())
                    .limit(1)
                )
            )
            .mappings()
            .first()
        )
        if not row:
            return None
        receipt = {k: row[k] for k in ("id", "version", "digest", "created_at")}
        receipt["candidate_digest"] = content_digest(row["summary"])
        if include_candidate:
            routes = await read_run_model_routes(conn, run.session_id, run.id)
            if not routes or not routes.items() <= (row["allowed_model_routes"] or {}).items():
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The published result does not permit this review route.",
                    403,
                )
            receipt["candidate"] = row["summary"]
        return receipt


async def publish_workspace_report(
    database: Database,
    run: Run,
    invocation: str,
    logical_key: str,
    report: HyperWorkspaceReportInput,
    lookup: ModelLookup | None = None,
    *,
    shared_limit: int,
) -> dict[str, Any]:
    limit = run.execution_limit
    if not limit:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "A managed work item is required.", 403)
    p, i, r = workspace_reports.c, invocations.c, runs.c
    digest = content_digest(report.model_dump(mode="json"))
    snapshot = None
    if report.kind == "needs_decision":
        async with database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            parent = await conn.scalar(
                select(work_items.c.objective_id).where(work_items.c.id == limit.work_item_id)
            )
            if parent and not await original_factual_rollup(conn, parent):
                snapshot = await progress_snapshot(
                    conn, parent, WorkItemQueue(database, shared_limit)
                )
    async with database.transaction() as tx:
        owned = (
            (
                await tx.connection.execute(
                    live_owner()
                    .join(invocations, i.run_id == r.id)
                    .where(
                        r.id == run.id,
                        r.generation == run.generation,
                        r.status == "running",
                        work_items.c.id == limit.work_item_id,
                        assignments.c.run_limit_ref == limit.id,
                        i.id == invocation,
                        i.generation == run.generation,
                        i.parent_id.is_(None),
                        i.status == "running",
                        i.snapshot_json["kind"].as_string() == "main_agent",
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if owned is None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The workspace report's execution is no longer current.",
                403,
            )
        existing = (
            await tx.connection.execute(
                select(p.id, p.content_digest).where(
                    p.run_id == run.id,
                    p.generation == run.generation,
                    p.invocation_id == invocation,
                    p.logical_key == logical_key,
                )
            )
        ).one_or_none()
        if existing:
            if existing.content_digest != digest:
                raise ServiceError(
                    ErrorCode.IDEMPOTENCY_CONFLICT,
                    "This report already has different content.",
                    409,
                )
            return {"report_id": existing.id, "version": 1, "recorded": True}
        routes = await read_run_model_routes(tx.connection, run.session_id, run.id)
        identity, instant = new_id("hreport"), utc_now()
        now = instant.isoformat()
        await tx.connection.execute(
            insert(workspace_reports).values(
                id=identity,
                objective_id=owned.objective_id,
                work_item_id=owned.task_id,
                run_id=run.id,
                generation=run.generation,
                invocation_id=invocation,
                logical_key=logical_key,
                kind=report.kind,
                summary=report.summary,
                content_digest=digest,
                allowed_model_routes=routes,
                created_at=now,
                updated_at=now,
            )
        )
        if report.workspace_purpose:
            profile = (
                await tx.connection.execute(
                    current_report_sources()
                    .with_only_columns(workspaces.c.location_epoch, workspaces.c.purpose_revision)
                    .where(p.id == identity)
                )
            ).first()
            if profile:
                await record_purpose(
                    tx.connection,
                    owned.workspace_id,
                    identity,
                    report.workspace_purpose,
                    report.summary,
                    profile.location_epoch,
                    profile.purpose_revision,
                )
        if report.kind == "result" or report.workspace_purpose:
            await record_activity(tx, owned.task_id, instant)
        if snapshot is not None and not await original_factual_rollup(
            tx.connection, owned.objective_id
        ):
            await admit_review(
                tx, database, owned.objective_id, snapshot, lookup, report_id=identity
            )
        conversation_progress = (
            report.kind == "progress"
            and (await read_preferences(tx.connection)).progress_in_conversation
        )
        if conversation_progress:
            await received_reply(tx.connection, owned.objective_id, "progress-" + identity, now)
        if report.kind in {"result", "needs_decision"}:
            await publish_subject(
                tx,
                owned.objective_id,
                "workspace_report",
                identity,
                1,
                {"task_id": owned.task_id, "run_id": run.id, "generation": run.generation},
                instant,
            )
        await tx.append_event(
            EventDraft(
                type="hyper.task.changed",
                payload={
                    "objective_id": owned.objective_id,
                    "task_id": owned.task_id,
                    "source_version": 1,
                    "generation": run.generation,
                    "run_status": "running",
                    **({"conversation_message": True} if conversation_progress else {}),
                    **(
                        {"workspace_id": owned.workspace_id}
                        if report.kind == "result" or report.workspace_purpose
                        else {}
                    ),
                },
            )
        )
    return {"report_id": identity, "version": 1, "recorded": True}
