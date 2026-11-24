"""Record authorized model context and page through its original, versioned sources."""

from collections.abc import Sequence

from sqlalchemy import insert, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_context import (
    HyperContextDecision,
    HyperContextSource,
    HyperContextSources,
    HyperObjectiveContext,
)
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.serialization import canonical_json, content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.contracts.api.coordinator_models import FrozenCoordinationModel
from zeekagent.modules.storage.internal.application.jobs import JobLease
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.context_passages import (
    context_unavailable as unavailable,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.context_passages import (
    has_published_window,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.context_tables import (
    context_decisions,
    context_sources,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_rules import files_current
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.modules.storage.internal.persistence.hyperagent.memory_sources import (
    available_memories,
    require_memories,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.review_materials import (
    review_materials,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    target_resolutions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import Database, database_epoch


async def record_context(
    database: Database,
    lease: JobLease,
    decision: str,
    model: str,
    route: CoordinationRoute,
    sources: Sequence[HyperContextSource],
    requirements_revision: int | None = None,
) -> None:
    p, g, j = lease.payload, objectives.c, jobs.c
    values = [s.model_dump(mode="json", exclude={"available", "label"}) for s in sources]
    # Only current, authorized reads may add display names to a report link.
    for value in values:
        if "report" in value:
            value["report"]["workspace_name"] = ""
    async with database.transaction() as tx:
        conn = tx.connection
        revision = await conn.scalar(
            select(g.requirements_revision).where(
                g.id == p["objective_id"],
                g.context_epoch == p["context_epoch"],
                g.input_revision == p["input_revision"],
                g.control_epoch == p["control_epoch"],
                ~g.review_required,
                g.intent == "active",
                select(j.id)
                .where(j.id == lease.job.id, j.status == "running", j.worker_token == lease.token)
                .exists(),
            )
        )
        if revision is None or await database_epoch(conn) != p["database_epoch"]:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The coordination request changed.", 409
            )
        if lease.job.kind == "hyper_coordination":
            files = tuple(
                (source.resource_id, source.version)
                for source in sources
                if source.kind == "file_handoff"
            )
            if not await files_current(conn, decision, files):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The authorized file selection changed.",
                    409,
                    details={"reason": "coordination_source_changed"},
                )
        await require_memories(conn, [s for s in sources if s.kind == "memory"], route)
        receipt = new_id("hcontext")
        stored = await conn.scalar(
            sqlite_insert(context_decisions)
            .values(
                id=receipt,
                objective_id=p["objective_id"],
                decision_id=decision,
                job_id=lease.job.id,
                attempt=lease.job.attempts,
                kind="planning" if lease.job.kind == "hyper_coordination" else "report_review",
                model_ref=model,
                provider_id=route.provider_id,
                endpoint_ref=route.endpoint_ref,
                input_revision=p["input_revision"],
                context_epoch=p["context_epoch"],
                control_epoch=p["control_epoch"],
                requirements_revision=requirements_revision
                if requirements_revision is not None
                else revision,
                prepared_at=utc_now().isoformat(),
                source_count=len(values),
            )
            .on_conflict_do_nothing()
            .returning(context_decisions.c.id)
        )
        if not stored:
            return
        if values:
            await conn.execute(
                insert(context_sources),
                [
                    {"receipt_id": receipt, "ordinal": i, "reference": v}
                    for i, v in enumerate(values, 1)
                ],
            )
        await tx.append_event(
            EventDraft(
                type="hyper.context.recorded",
                job_id=lease.job.id,
                payload={
                    "objective_id": p["objective_id"],
                    "decision_id": decision,
                    "context_epoch": p["context_epoch"],
                },
            )
        )


class ContextRecorder:
    def __init__(
        self,
        database: Database,
        lease: JobLease,
        decision: str,
        sources: Sequence[HyperContextSource],
        requirements_revision: int | None = None,
    ):
        self.database, self.lease, self.decision = database, lease, decision
        self.sources, self.requirements_revision = sources, requirements_revision
        self.recorded: set[tuple[str, CoordinationRoute]] = set()

    async def record(
        self, actual: ModelBinding, frozen: FrozenCoordinationModel, route: CoordinationRoute
    ) -> bool:
        model = (
            frozen.model_ref
            if route.provider_id == frozen.provider_id and actual.profile.name == frozen.model_name
            else actual.model_ref
        )
        if (model, route) not in self.recorded:
            await record_context(
                self.database,
                self.lease,
                self.decision,
                model,
                route,
                self.sources,
                self.requirements_revision,
            )
            self.recorded.add((model, route))
            return True
        return False


async def context_page(
    conn: AsyncConnection, goal: str, decision: str | None, limit: int, after: str | None
) -> HyperObjectiveContext:
    epoch = await conn.scalar(select(objectives.c.context_epoch).where(objectives.c.id == goal))
    if epoch is None:
        raise unavailable()
    d = context_decisions.c
    scope = await DirectoryCursor.for_query(
        conn, "context_decisions", canonical_json([goal, decision, epoch if not decision else None])
    )
    query = select(context_decisions).where(
        d.objective_id == goal, d.decision_id == decision if decision else d.context_epoch == epoch
    )
    if after:
        query = query.where(d.position < int(scope.after(after)))
    rows = (await conn.execute(query.order_by(d.position.desc()).limit(limit + 1))).mappings().all()
    return HyperObjectiveContext(
        objective_id=goal,
        database_epoch=scope.database_epoch,
        context_epoch=epoch,
        items=[
            HyperContextDecision.model_validate(
                {key: r[key] for key in HyperContextDecision.model_fields}
            )
            for r in rows[:limit]
        ],
        next_cursor=scope.encode(str(rows[limit - 1].position)) if len(rows) > limit else None,
    )


async def source_page(
    conn: AsyncConnection, goal: str, receipt: str, limit: int, after: str | None
) -> HyperContextSources:
    d, g, s = context_decisions.c, objectives.c, context_sources.c
    owner = (
        await conn.execute(
            select(
                d.input_revision,
                d.provider_id,
                d.endpoint_ref,
                has_published_window().label("segmented_plan"),
                g.review_required,
                g.input_revision.label("current_plan"),
            )
            .join(objectives, g.id == d.objective_id)
            .where(d.id == receipt, d.objective_id == goal)
        )
    ).one_or_none()
    if not owner:
        raise unavailable()
    scope = await DirectoryCursor.for_query(
        conn, "context_sources", canonical_json([goal, receipt])
    )
    rows = (
        await conn.execute(
            select(s.ordinal, s.reference)
            .where(s.receipt_id == receipt, s.ordinal > (int(scope.after(after)) if after else 0))
            .order_by(s.ordinal)
            .limit(limit + 1)
        )
    ).all()
    items = [HyperContextSource.model_validate(row.reference) for row in rows[:limit]]
    # Re-resolve a page in batches. Reading the receipt never dispatches a model or a project tool.
    originals = {item.input_id for item in items if item.input_id and item.kind != "memory"}
    original_versions = (
        {
            r.id: (r.input_revision, r.content_digest)
            for r in await conn.execute(
                select(inputs.c.id, inputs.c.input_revision, inputs.c.content_digest).where(
                    inputs.c.objective_id == goal,
                    inputs.c.issuer_kind == "user",
                    inputs.c.id.in_(originals),
                )
            )
        }
        if originals
        else {}
    )
    rule_ids = [i.resource_id for i in items if i.kind == "file_handoff"]
    rules = {}
    if rule_ids:
        rule_rows = await conn.execute(
            select(file_rules.c.id, file_rules.c.version).where(
                file_rules.c.objective_id == goal,
                file_rules.c.status == "active",
                file_rules.c.id.in_(rule_ids),
            )
        )
        rules = {row.id: row.version for row in rule_rows}
    task_ids = [i.resource_id for i in items if i.kind == "work_item"]
    tasks = {}
    if task_ids:
        w, t = work_items.c, target_resolutions.c
        tasks = {
            r.id: r
            for r in await conn.execute(
                select(w.id, w.version, t.outcome, workspaces.c.display_name)
                .select_from(
                    work_items.join(
                        target_resolutions,
                        (t.work_item_id == w.id) & (t.input_revision == w.input_revision),
                    ).join(workspaces, workspaces.c.id == w.workspace_id)
                )
                .where(
                    w.objective_id == goal,
                    w.id.in_(task_ids),
                    w.management_state == "managed",
                    w.input_revision == owner.current_plan,
                    workspaces.c.deleted_at.is_(None),
                    workspaces.c.archived_at.is_(None),
                )
            )
        }
    reports = [item.report for item in items if item.report]
    visible = {}
    if reports and not owner.review_required and owner.input_revision == owner.current_plan:
        try:
            data = await review_materials(
                conn, goal, owner.input_revision, reports, require_all=False
            )
        except ServiceError as error:
            if error.details.get("reason") != "coordination_source_unavailable":
                raise
        else:
            actual_route = CoordinationRoute(owner.provider_id, owner.endpoint_ref)
            visible = {
                ref.id: (ref, content_digest(fact.text))
                for ref, fact in data.reports
                if all(
                    s.policy.permits(actual_route, "coordinate")
                    for s in (*data.goal.sources, *fact.sources)
                )
            }
    memories = await available_memories(
        conn,
        [s for s in items if s.kind == "memory"],
        CoordinationRoute(owner.provider_id, owner.endpoint_ref),
    )
    for item in items:
        if item.kind == "memory":
            item.available = not owner.review_required and item.resource_id in memories
        elif item.report:
            live = visible.get(item.resource_id)
            item.available = bool(
                live
                and live[0].model_dump(exclude={"workspace_name"})
                == item.report.model_dump(exclude={"workspace_name"})
                and live[1] == item.projection_digest
            )
            item.report = live[0] if live and item.available else None
        elif item.kind == "work_item":
            task = tasks.get(item.resource_id)
            item.available = bool(
                not owner.review_required
                and task
                and task.version == item.version
                and content_digest(
                    {"task_id": task.id, "workspace": task.display_name, "outcome": task.outcome}
                )
                == item.digest
            )
            if item.available and task:
                item.label = f"{task.display_name} · {task.outcome}"
        else:
            original = original_versions.get(item.input_id) if item.input_id else None
            expected_digest = item.digest if item.kind == "user_input" else item.input_digest
            item.available = bool(
                original
                and original[0] == item.input_revision
                and (expected_digest is None or original[1] == expected_digest)
            )
            if item.kind == "file_handoff":
                item.available = item.available and rules.get(item.resource_id) == item.version
            elif item.kind == "user_input":
                item.has_planning_passages = bool(
                    owner.segmented_plan and item.included and item.available
                )
    return HyperContextSources(
        items=items,
        next_cursor=scope.encode(str(rows[limit - 1].ordinal)) if len(rows) > limit else None,
    )
