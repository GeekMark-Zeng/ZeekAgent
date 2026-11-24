"""Freeze deliberately reported facts once at a stable decision and verify their live owners."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from pydantic import JsonValue
from sqlalchemy import Select, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.coordination_memories import PreparedReportLessons
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.jobs import HyperExperienceJobResult, Job
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordinator_models import (
    CoordinationIndexRoute,
    FrozenCoordinationModel,
)
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_routes import (
    has_file_history,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    newer_report_exists,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    permits_report_index,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    transitions,
    work_items,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_access import read_run_model_routes
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.modules.storage.internal.persistence.settings_tables import settings_views
from zeekagent.modules.storage.internal.persistence.transactions import Transaction, database_epoch

ACTION = "extract_report_experience"


def unavailable() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The report is no longer eligible for coordination memory.",
        409,
        details={"reason": "experience_source_changed"},
    )


def eligible_reports() -> Select[Any]:
    return current_report_sources().where(~newer_report_exists())


async def finish_experience(tx: Transaction, job: Job) -> None:
    t = transitions.c
    reason = job.result.reason if isinstance(job.result, HyperExperienceJobResult) else job.status
    source = select(jobs.c.payload_json["transition_id"].as_string()).where(jobs.c.id == job.id)
    await tx.connection.execute(
        update(transitions)
        .where(
            t.id == source.scalar_subquery(),
            t.action == ACTION,
            t.job_id == job.id,
            t.status == "queued",
        )
        .values(
            status="skipped" if job.status == "succeeded" else job.status,
            reason=reason,
            coordinator_binding_snapshot=None,
            updated_at=utc_now().isoformat(),
        )
    )


async def schedule_experiences(
    tx: Transaction, goal: str, revision: int, reports: Collection[str] | None = None
) -> None:
    if reports is not None and not reports:
        return
    p, w, g, t = workspace_reports.c, work_items.c, objectives.c, transitions.c
    config = config_snapshots.c.snapshot_json
    # Do not resolve model routes or read report bodies in the completion writer.
    rows = (
        select(
            p.id,
            p.version,
            p.content_digest,
            g.control_epoch,
            g.context_epoch,
            w.control_epoch.label("task_epoch"),
        )
        .select_from(
            workspace_reports.join(work_items, w.id == p.work_item_id)
            .join(objectives, g.id == p.objective_id)
            .join(runs, runs.c.id == p.run_id)
            .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
        )
        .where(
            p.objective_id == goal,
            w.input_revision == revision,
            config[("memory", "automatic_extraction")].as_boolean().is_(True),
            ~newer_report_exists(),
            ~select(t.id)
            .where(
                t.scope_kind == "workspace_report",
                t.scope_id == p.id,
                t.action == ACTION,
                t.expected_version == p.version,
                t.cause_ref == p.content_digest,
            )
            .exists(),
        )
    )
    if reports is not None:
        rows = rows.where(p.id.in_(reports))
    records = (await tx.connection.execute(rows)).all()
    if not records:
        return
    epoch, now = await database_epoch(tx.connection), utc_now().isoformat()
    for row in records:
        identity = new_id("htransition")
        reserved = await tx.connection.scalar(
            insert(transitions)
            .values(
                id=identity,
                objective_id=goal,
                scope_kind="workspace_report",
                scope_id=row.id,
                cause_ref=row.content_digest,
                expected_version=row.version,
                input_revision=revision,
                database_epoch=epoch,
                action=ACTION,
                status="queued",
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing()
            .returning(t.id)
        )
        if reserved:
            job = await JobService.enqueue_in_transaction(
                tx,
                "hyper_experience",
                {
                    "transition_id": identity,
                    "report_id": row.id,
                    "control_epoch": row.control_epoch,
                    "context_epoch": row.context_epoch,
                    "task_epoch": row.task_epoch,
                },
                recovery_policy="restart",
            )
            await tx.connection.execute(
                update(transitions).where(t.id == identity).values(job_id=job.body["job_id"])
            )


@dataclass(frozen=True)
class ExperienceSource:
    report: HyperReportReference
    summary: str
    objective_id: str
    input_id: str
    input_revision: int
    input_digest: str
    origin_model: FrozenCoordinationModel
    routes: dict[str, str]
    index_route: CoordinationIndexRoute | None


async def report_routes(conn: AsyncConnection, session: str, run: str) -> dict[str, str]:
    # A file designated for a particular receiver cannot become a cross-objective lesson.
    if await has_file_history(conn, session, run):
        return {}
    try:
        return await read_run_model_routes(conn, session, run)
    except ServiceError as error:
        if error.code not in (ErrorCode.PERMISSION_DENIED, ErrorCode.RESOURCE_NOT_FOUND):
            raise
        return {}


async def extraction_source(conn: AsyncConnection, lease: JobLease) -> ExperienceSource:
    t, p, w, g, u = transitions.c, workspace_reports.c, work_items.c, objectives.c, inputs.c
    origin = transitions.alias("experience_instruction")
    payload = lease.payload
    query = (
        eligible_reports()
        .join(transitions, (t.scope_id == p.id) & (t.objective_id == g.id))
        .join(inputs, (u.objective_id == g.id) & (u.input_revision == w.input_revision))
        .join(
            origin,
            (origin.c.cause_ref == u.id)
            & (origin.c.objective_id == g.id)
            & (origin.c.action == "coordinate_input"),
        )
        .join(jobs, jobs.c.id == t.job_id)
        .join(config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id)
        .add_columns(
            p.id,
            p.kind,
            p.summary,
            p.version,
            p.content_digest.label("digest"),
            p.allowed_model_routes,
            u.id.label("input_id"),
            u.input_revision,
            u.content_digest,
            origin.c.coordinator_binding_snapshot,
            config_snapshots.c.snapshot_json[("source_digests", "coordination_index")]
            .as_string()
            .label("index_digest"),
        )
        .where(
            t.id == payload["transition_id"],
            t.action == ACTION,
            t.scope_kind == "workspace_report",
            t.status == "queued",
            t.expected_version == p.version,
            t.cause_ref == p.content_digest,
            t.input_revision == w.input_revision,
            t.database_epoch == await database_epoch(conn),
            jobs.c.id == lease.job.id,
            jobs.c.worker_token == lease.token,
            jobs.c.status == "running",
            g.intent == "active",
            w.intent == "active",
            g.control_epoch == payload["control_epoch"],
            g.context_epoch == payload["context_epoch"],
            w.control_epoch == payload["task_epoch"],
            p.id == payload["report_id"],
            u.issuer_kind == "user",
            u.issuer_ref == "local_user",
        )
    )
    row = (await conn.execute(query)).mappings().one_or_none()
    if row is None or not row.coordinator_binding_snapshot:
        raise unavailable()
    ref = HyperReportReference.model_validate(
        {k: row[k] for k in HyperReportReference.model_fields}
    )
    model = FrozenCoordinationModel.model_validate(row.coordinator_binding_snapshot)
    live = await report_routes(conn, ref.session_id, ref.run_id)
    routes = {
        k: v
        for k, v in row.allowed_model_routes.items()
        if live.get(k) == v and model.coordination_routes.get(k) == v
    }
    if not routes:
        raise unavailable()
    index_route = model.index_route
    if index_route and (
        index_route.provider_id not in routes
        or row.index_digest != content_digest(index_route.model_dump(mode="json"))
        or not await permits_report_index(
            conn, row.objective_id, row.input_revision, ref.task_id, index_route
        )
    ):
        index_route = None
    return ExperienceSource(
        ref,
        row.summary,
        row.objective_id,
        row.input_id,
        row.input_revision,
        row.content_digest,
        model,
        routes,
        index_route,
    )


async def extraction_settings_current(
    conn: AsyncConnection, workspace: str, expected: str | None
) -> bool:
    views = settings_views.c
    settings = dict(
        (
            await conn.execute(
                select(views.id, views.snapshot_json).where(
                    views.id.in_(("settings-service", "settings-" + workspace))
                )
            )
        )
        .tuples()
        .all()
    )
    user = settings.get("settings-service", {}).get("effective", {}).get("memory", {})
    override = settings.get("settings-" + workspace, {}).get("overrides", {}).get("memory", {})
    return bool(
        user.get("automatic_extraction")
        and override.get("automatic_extraction", True)
        and user.get("extraction_model_ref") == expected
        and override.get("extraction_model_ref", expected) == expected
    )


def source_policy(source: ExperienceSource) -> dict[str, JsonValue]:
    return {
        "config_revision": source.origin_model.config_revision,
        "routes": dict(source.routes),
        "report": source.report.model_dump(mode="json"),
        **(
            {"index_route": source.index_route.model_dump(mode="json")}
            if source.index_route
            else {}
        ),
    }


async def require_extraction(
    conn: AsyncConnection,
    lease: JobLease,
    frozen: ExperienceSource,
    routes: dict[str, str],
    model_ref: str | None,
) -> None:
    current = await extraction_source(conn, lease)
    if (
        current != frozen
        or not routes
        or not routes.items() <= current.routes.items()
        or not await extraction_settings_current(conn, current.report.workspace_id, model_ref)
    ):
        raise unavailable()


async def prepared_lessons(conn: AsyncConnection, lease: JobLease) -> PreparedReportLessons | None:
    t = transitions.c
    data = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.id == lease.payload["transition_id"],
            t.job_id == lease.job.id,
            t.action == ACTION,
            t.status == "queued",
        )
    )
    return PreparedReportLessons.model_validate(data) if data else None


async def save_lessons(
    tx: Transaction,
    lease: JobLease,
    frozen: ExperienceSource,
    draft: PreparedReportLessons,
    model_ref: str | None,
) -> None:
    await require_extraction(tx.connection, lease, frozen, draft.routes, model_ref)
    await tx.connection.execute(
        update(transitions)
        .where(transitions.c.id == lease.payload["transition_id"])
        .values(
            coordinator_binding_snapshot=draft.model_dump(mode="json"),
            updated_at=utc_now().isoformat(),
        )
    )
