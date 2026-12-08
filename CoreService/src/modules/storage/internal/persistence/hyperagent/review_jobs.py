"""Admit report analyses independently from plans and publish only against still-valid sources."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_inquiries import (
    HyperAcceptanceAssignment,
    HyperDependencyChange,
    HyperProgressSnapshot,
    HyperReportReference,
)
from zeekagent.domain.jobs import HyperReviewJobResult, JobResult
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.contracts.api.coordinator_models import FrozenCoordinationModel, ModelLookup
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.hyperagent.assignment_options import (
    AssignmentOptions,
    assignment_options,
    invalid,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_activity import (
    received_reply,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.dependency_options import (
    DependencyOptions,
    conflict,
    dependency_options,
    require_dependency_scope,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.experience_sources import (
    schedule_experiences,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.memory_sources import (
    require_memories,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.planning import frozen_model
from zeekagent.modules.storage.internal.persistence.hyperagent.review_assignments import (
    apply_assignments,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.review_dependencies import (
    apply_dependencies,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.review_materials import (
    ReviewMaterials,
    review_materials,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.synthesis import require_synthesis
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    inquiries,
    objectives,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)


def stale() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "This report analysis was superseded.",
        409,
        details={"reason": "report_sources_changed"},
    )


async def admit_review(
    tx: Transaction,
    database: Database,
    goal: str,
    snapshot: HyperProgressSnapshot,
    lookup: ModelLookup | None,
    *,
    input_id: str | None = None,
    report_id: str | None = None,
    references: list[HyperReportReference] | None = None,
) -> str:
    conn, q, g = tx.connection, inquiries.c, objectives.c
    parent = (
        await conn.execute(
            select(
                g.input_revision, g.control_epoch, g.context_epoch, g.intent, g.review_required
            ).where(g.id == goal)
        )
    ).one()
    model: FrozenCoordinationModel | None = None
    reason = None
    if (
        parent.review_required
        or parent.intent != "active"
        or snapshot.plan_revision != parent.input_revision
    ):
        reason = "objective_not_active"
    elif references == []:
        reason = "no_workspace_reports"
    elif lookup:
        try:
            settings, revision = await selection(conn)
            model = frozen_model(settings, revision, lookup)
        except ServiceError as error:
            reason = str(error.details.get("reason") or error.code.value)
    else:
        reason = "coordinator_unavailable"
    epoch = await database_epoch(conn)
    if report_id and model:
        # Only an unstarted round with the same route and controls may collect more reports.
        rounds = await conn.execute(
            select(q.id, q.model_snapshot)
            .join(jobs, jobs.c.id == q.job_id)
            .where(
                q.objective_id == goal,
                q.input_id.is_(None),
                q.status == "queued",
                jobs.c.status == "queued",
                jobs.c.attempts == 0,
                jobs.c.payload_json["synthesis"].as_boolean().is_(None),
                q.model_snapshot["binding_digest"].as_string() == model.binding_digest,
                q.model_snapshot["provider_id"].as_string() == model.provider_id,
                q.model_snapshot["config_revision"].as_integer() == model.config_revision,
                jobs.c.payload_json["input_revision"].as_integer() == parent.input_revision,
                jobs.c.payload_json["control_epoch"].as_integer() == parent.control_epoch,
                jobs.c.payload_json["context_epoch"].as_integer() == parent.context_epoch,
                jobs.c.payload_json["database_epoch"].as_string() == epoch,
            )
        )
        queued = next(
            (
                row.id
                for row in rounds
                if FrozenCoordinationModel.model_validate(row.model_snapshot) == model
            ),
            None,
        )
        if queued:
            await conn.execute(
                update(workspace_reports)
                .where(workspace_reports.c.id == report_id)
                .values(review_id=queued)
            )
            return str(queued)
    identity = input_id or new_id("hreview")
    job_id = None
    if model:
        accepted = await JobService(database).enqueue_in_transaction(
            tx,
            "hyper_review",
            {
                "review_id": identity,
                "objective_id": goal,
                "input_revision": parent.input_revision,
                "control_epoch": parent.control_epoch,
                "context_epoch": parent.context_epoch,
                "database_epoch": epoch,
            },
            recovery_policy="restart",
        )
        job_id = accepted.body["job_id"]
    values: dict[str, Any] = {
        "status": "queued" if model else "blocked",
        "reason": reason,
        "job_id": job_id,
        "model_snapshot": model.model_dump(mode="json") if model else None,
        "source_manifest": [r.model_dump(mode="json") for r in references] if references else None,
    }
    if input_id:
        await conn.execute(update(inquiries).where(q.id == identity).values(**values))
        if not model:
            await received_reply(conn, goal, "reply-" + input_id, utc_now().isoformat())
    else:
        await conn.execute(
            insert(inquiries).values(
                id=identity,
                objective_id=goal,
                kind="review",
                snapshot=snapshot.model_dump(mode="json"),
                **values,
            )
        )
        await conn.execute(
            update(workspace_reports)
            .where(workspace_reports.c.id == report_id)
            .values(review_id=identity)
        )
    return identity


async def active_review(conn: AsyncConnection, lease: JobLease) -> RowMapping:
    p, q, g = lease.payload, inquiries.c, objectives.c
    row = (
        (
            await conn.execute(
                select(
                    inquiries,
                    inputs.c.text,
                    inputs.c.input_revision.label("question_revision"),
                    inputs.c.content_digest,
                )
                .select_from(
                    inquiries.join(objectives, g.id == q.objective_id)
                    .join(jobs, jobs.c.id == q.job_id)
                    .outerjoin(inputs, inputs.c.id == q.input_id)
                )
                .where(
                    q.id == p["review_id"],
                    q.objective_id == p["objective_id"],
                    q.status == "queued",
                    q.job_id == lease.job.id,
                    jobs.c.worker_token == lease.token,
                    jobs.c.status == "running",
                    g.input_revision == p["input_revision"],
                    g.control_epoch == p["control_epoch"],
                    g.context_epoch == p["context_epoch"],
                    g.intent == "active",
                    ~g.review_required,
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None or await database_epoch(conn) != p["database_epoch"]:
        raise stale()
    return row


def permit_materials(data: ReviewMaterials, route: CoordinationRoute) -> None:
    for fact in (data.goal, *(fact for _, fact in data.reports)):
        if any(not source.policy.permits(route, "coordinate") for source in fact.sources):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "A report does not allow this model route.",
                403,
                details={"reason": "required_source_route_denied"},
            )


async def recheck(
    conn: AsyncConnection,
    lease: JobLease,
    refs: list[HyperReportReference],
    signature: str,
    route: CoordinationRoute,
) -> None:
    current = await active_review(conn, lease)
    data = await review_materials(
        conn,
        current.objective_id,
        int(str(lease.payload["input_revision"])),
        refs,
        include_execution=bool(lease.payload.get("synthesis")),
    )
    if data.signature != signature:
        raise stale()
    permit_materials(data, route)
    if lease.payload.get("synthesis"):
        await require_synthesis(conn, lease, refs, (route.provider_id, route.endpoint_ref))


@dataclass
class ReviewRequest:
    model: FrozenCoordinationModel
    question: str | None
    materials: ReviewMaterials
    required_sources: set[str]
    options: AssignmentOptions | None
    dependencies: DependencyOptions | None
    question_reference: HyperContextSource | None
    synthesis: list[str]


class ReviewJournal:
    def __init__(self, database: Database):
        self.database = database

    async def load(self, lease: JobLease) -> ReviewRequest:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            row = await active_review(conn, lease)
            refs = (
                [HyperReportReference.model_validate(r) for r in row.source_manifest]
                if row.source_manifest
                else None
            )
            data = await review_materials(
                conn,
                row.objective_id,
                int(str(lease.payload["input_revision"])),
                refs,
                row.id,
                include_execution=bool(lease.payload.get("synthesis")),
            )
            required = set(
                await conn.scalars(
                    select(workspace_reports.c.id).where(workspace_reports.c.review_id == row.id)
                )
            )
            if not required.issubset(ref.id for ref, _ in data.reports):
                raise stale()
            frozen = FrozenCoordinationModel.model_validate(row.model_snapshot)
            question = None
            if row.input_id:
                if row.text is None or content_digest(row.text) != row.content_digest:
                    raise stale()
                question = HyperContextSource(
                    kind="user_input",
                    resource_id=row.input_id,
                    version=row.question_revision,
                    digest=row.content_digest,
                    policy_revision=frozen.config_revision,
                    included=True,
                    input_id=row.input_id,
                    input_revision=row.question_revision,
                )
            reporters = {ref.task_id for ref, _ in data.reports if ref.id in required}
            automatic = bool(reporters) and row.input_id is None
            synthesis = []
            if lease.payload.get("synthesis"):
                if not refs:
                    raise stale()
                synthesis = await require_synthesis(conn, lease, refs)
                required = {r.id for r in refs}
                automatic = False
            return ReviewRequest(
                frozen,
                "\n".join(synthesis) if synthesis else row.text,
                data,
                required,
                await assignment_options(
                    conn,
                    row.objective_id,
                    data.goal.sources[0].version,
                    reporters,
                )
                if automatic
                else None,
                await dependency_options(
                    conn, row.objective_id, data.goal.sources[0].version, reporters
                )
                if automatic
                else None,
                question,
                synthesis,
            )

    async def authorize(
        self,
        lease: JobLease,
        refs: list[HyperReportReference],
        signature: str,
        route: CoordinationRoute,
        assignment_source: str | None = None,
        *,
        memories: Sequence[HyperContextSource] = (),
        dependencies: DependencyOptions | None = None,
    ) -> None:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            await recheck(conn, lease, refs, signature, route)
            if assignment_source:
                routes = await source_model_routes(conn, "mandate:" + assignment_source)
                if routes.get(route.provider_id) != route.endpoint_ref:
                    raise invalid("required_source_route_denied")
            if dependencies:
                await require_dependency_scope(
                    conn,
                    str(lease.payload["objective_id"]),
                    dependencies.revision,
                    dependencies.source,
                    dependencies.manifest_revision,
                    dependencies.rule_versions,
                    dependencies.member_versions,
                )
            await require_memories(conn, memories, route)


async def apply_review_changes(
    tx: Transaction, lease: JobLease, current: RowMapping, result: HyperReviewJobResult, plan: int
) -> tuple[list[HyperAcceptanceAssignment], list[HyperDependencyChange]]:
    conn = tx.connection
    assigned: list[HyperAcceptanceAssignment] = []
    changed: list[HyperDependencyChange] = []
    if current.input_id is not None:
        raise invalid()
    required = set(
        await conn.scalars(
            select(workspace_reports.c.id).where(workspace_reports.c.review_id == current.id)
        )
    )
    reporters = {ref.task_id for ref in result._references if ref.id in required}
    options = None
    if result._assignments:
        options = await assignment_options(
            conn, current.objective_id, plan, reporters, result._assignments
        )
        if (
            not options
            or options.source != result._assignment_source
            or options.fence(result._assignments, result._references, required, rechecking=True)
            != result._assignment_fence
        ):
            raise invalid("assignment_scope_changed")
    routing = None
    if result._dependency_changes:
        routing = await dependency_options(conn, current.objective_id, plan, reporters)
        if (
            not routing
            or routing.source != result._assignment_source
            or routing.fence(result._dependency_changes, result._references, required)
            != result._dependency_fence
        ):
            raise conflict()
    # A rejected recipient or withdrawn permission rolls back the entire batch.
    async with conn.begin_nested():
        version = await conn.scalar(
            update(objectives)
            .where(objectives.c.id == current.objective_id)
            .values(
                closure="open",
                requirements_revision=objectives.c.requirements_revision + 1,
                version=objectives.c.version + 1,
                updated_at=utc_now().isoformat(),
            )
            .returning(objectives.c.version)
        )
        assert version is not None
        epoch = str(lease.payload["database_epoch"])
        if routing:
            changed = await apply_dependencies(
                tx,
                current.objective_id,
                plan,
                epoch,
                current.id,
                routing,
                result._dependency_changes,
                result._references,
            )
        if options:
            assigned = await apply_assignments(
                tx,
                current.objective_id,
                plan,
                epoch,
                current.id,
                options,
                result._assignments,
                result._references,
                version,
            )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={"objective_id": current.objective_id, "version": version},
            )
        )
        if routing and any(
            routing.offered[c.option_id].retained_edge for c in result._dependency_changes
        ):
            from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
                publish_completion,
            )

            await publish_completion(
                tx,
                routing.offered[result._dependency_changes[0].option_id].recipient.id,
            )
    if routing:
        tx.may_enable_managed_work = True
    tx.may_unblock_runs = True
    return assigned, changed


async def publish_review(
    tx: Transaction, lease: JobLease, result: JobResult, *, jobs: JobService
) -> None:
    assert isinstance(result, HyperReviewJobResult)
    q, conn = inquiries.c, tx.connection
    assigned: list[HyperAcceptanceAssignment] = []
    changed: list[HyperDependencyChange] = []
    state = (
        "answered"
        if result._analysis
        else ("superseded" if result.reason == "report_sources_changed" else "blocked")
    )
    current = None
    try:
        current = await active_review(conn, lease)
        if result._analysis:
            if not result._source_signature or not result._references or not result._checked_routes:
                raise stale()
            model = FrozenCoordinationModel.model_validate(current.model_snapshot)
            data = await review_materials(
                conn,
                current.objective_id,
                int(str(lease.payload["input_revision"])),
                result._references,
                include_execution=bool(lease.payload.get("synthesis")),
            )
            if data.signature != result._source_signature:
                raise stale()
            for provider, endpoint in result._checked_routes.items():
                if model.coordination_routes.get(provider) != endpoint:
                    raise stale()
                permit_materials(data, CoordinationRoute(provider, endpoint))
                if lease.payload.get("synthesis"):
                    if result._synthesis is None:
                        raise stale()
                    await require_synthesis(conn, lease, result._references, (provider, endpoint))
                await require_memories(
                    conn, result._memory_sources, CoordinationRoute(provider, endpoint)
                )
            if result._assignment_source:
                routes = await source_model_routes(conn, "mandate:" + result._assignment_source)
                if not result._checked_routes.items() <= routes.items():
                    raise invalid("required_source_route_denied")
            plan = int(str(lease.payload["input_revision"]))
            if result._dependency_rules:
                await require_dependency_scope(
                    conn,
                    current.objective_id,
                    plan,
                    result._assignment_source or "",
                    result._dependency_revision,
                    result._dependency_rules,
                    result._dependency_members,
                )
            if result._assignments or result._dependency_changes:
                assigned, changed = await apply_review_changes(tx, lease, current, result, plan)
            if current.input_id is None and not lease.payload.get("synthesis"):
                await schedule_experiences(
                    tx,
                    current.objective_id,
                    plan,
                    [result._references[n - 1].id for n in result._analysis.source_numbers],
                )
    except ServiceError as error:
        result.reason = str(error.details.get("reason") or error.code.value)
        result._analysis = None
        state = "superseded" if result.reason == "report_sources_changed" else "blocked"
    if current is not None and result.reason == "coordination_memory_changed":
        replacement = await jobs.enqueue_in_transaction(
            tx, "hyper_review", dict(lease.payload), recovery_policy="restart"
        )
        await conn.execute(
            update(inquiries)
            .where(q.id == current.id, q.job_id == lease.job.id)
            .values(job_id=replacement.body["job_id"])
        )
        return
    await conn.execute(
        update(inquiries)
        .where(q.id == result.review_id, q.job_id == lease.job.id, q.status == "queued")
        .values(
            status=state,
            reason=result.reason,
            analysis={
                **result._analysis.model_dump(mode="json"),
                **(
                    {"synthesis": result._synthesis.model_dump(mode="json")}
                    if result._synthesis
                    else {}
                ),
                **(
                    {"assignment_source": result._assignment_source}
                    if result._assignment_source
                    else {}
                ),
                **(
                    {"assignments": [a.model_dump(mode="json") for a in assigned]}
                    if assigned
                    else {}
                ),
                **(
                    {"dependency_changes": [c.model_dump(mode="json") for c in changed]}
                    if changed
                    else {}
                ),
                **(
                    {"dependency_rules": result._dependency_rules}
                    if result._dependency_rules
                    else {}
                ),
            }
            if result._analysis
            else None,
            source_manifest=[r.model_dump(mode="json") for r in result._references]
            if result._analysis
            else None,
            processed_routes=result._checked_routes if result._analysis else None,
        )
    )
    if current is not None and current.input_id and state in ("answered", "blocked"):
        await received_reply(
            conn, current.objective_id, "reply-" + current.input_id, utc_now().isoformat()
        )
        await tx.append_event(
            EventDraft(
                type="hyper.input.changed",
                payload={
                    "objective_id": current.objective_id,
                    "input_id": current.input_id,
                },
            )
        )
    if lease.payload.get("synthesis") and current is not None:
        from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
            publish_goal_completion,
        )

        await publish_goal_completion(tx, current.objective_id, evidence_changed=True)
