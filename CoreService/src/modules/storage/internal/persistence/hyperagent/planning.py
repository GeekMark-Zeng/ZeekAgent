"""Atomic global model selection, coordination admission and publication fences."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import JSON, String, case, func, insert, null, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, Join

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_context import HyperContextSource
from zeekagent.domain.hyper_handoffs import HyperFileHandoff
from zeekagent.domain.hyper_native_reference import NativeRecipients, native_recipients
from zeekagent.domain.hyper_objectives import HyperModelPatch, HyperState
from zeekagent.domain.hyper_planning import HyperPlan, HyperPlanningReceipt, PlanView
from zeekagent.domain.hyper_synthesis import readonly_synthesis
from zeekagent.domain.hyper_workspace_policy import HyperWorkspacePolicy, HyperWorkspacePolicyPatch
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryInspection,
    project_directory_clause,
)
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.jobs import HyperCoordinationJobResult, JobResult
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.modules.contracts.api.coordination import CoordinationRoute
from zeekagent.modules.contracts.api.coordinator_models import (
    FrozenCoordinationModel,
    LoadUserModels,
    ModelLookup,
    PlanningInput,
    freeze_model,
)
from zeekagent.modules.contracts.api.permissions import PermissionLevel
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.hyperagent import (
    batch_plan_recovery,
    native_bindings,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.conversation_activity import (
    received_reply,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_reporting import (
    reporting_records,
    work_from_record,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import (
    control_deliveries,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_matching import (
    retain_file_directions,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_publication import (
    attach_publications,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_rules import (
    files_current,
    original_rules,
    planning_designations,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.memory_sources import (
    require_memories,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.optional_sources import (
    activate_deferred,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_continuations import (
    continue_native_work,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.private_passages import (
    retain_deliveries,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.project_directories import (
    link_directories,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_settings import (
    bind_receiver_settings,
    capture_receiver_settings,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import execution_capacity
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import (
    MODEL_SETTING,
    CoordinationSettings,
    selection,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    issue_source_mandate,
    latest_verification_choice,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_replacements import (
    allocates_replaced_work,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_requirements import (
    assign_sources,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    conversation_turns,
    inputs,
    inquiries,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.targets import TargetJournal
from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import refresh_readiness
from zeekagent.modules.storage.internal.persistence.hyperagent.workspace_policy import (
    read_policy,
    update_policy,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.workspace_registration import (
    WorkspaceRegistrationJournal,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs, plan_headings
from zeekagent.modules.storage.internal.persistence.tables import service_meta
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)


def resolve_pinned(ref: str | None, provider: str | None, lookup: ModelLookup) -> ModelBinding:
    binding = lookup(ref)
    if ref and binding.provider_resource_id != provider:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "The selected provider identity changed.",
            503,
            details={"reason": "coordinator_binding_changed"},
        )
    return binding


def frozen_model(
    config: CoordinationSettings, revision: int, lookup: ModelLookup
) -> FrozenCoordinationModel:
    model = freeze_model(
        resolve_pinned(config.model_ref, config.provider_id, lookup),
        revision,
        "explicit" if config.model_ref else "user_default",
        lookup,
    )
    model.index_route = lookup.index_route
    return model


def state_for(
    epoch: str, config: CoordinationSettings, version: int, lookup: ModelLookup
) -> HyperState:
    ref, provider = config.model_ref, config.provider_id
    source: Literal["explicit", "user_default"] = "explicit" if ref else "user_default"
    state = HyperState(
        database_epoch=epoch,
        enabled=config.enabled,
        dispatch_enabled=config.dispatch_enabled,
        max_active_work_items=config.max_active_work_items,
        config_revision=version,
        coordinator_model_ref=ref,
        effective_model_ref=None,
        model_source=source,
        model_status="ready",
    )
    try:
        state.effective_model_ref = resolve_pinned(ref, provider, lookup).model_ref
    except ServiceError as error:
        missing = error.details.get("configuration_required") == "model_ref"
        state.model_status = "unconfigured" if missing else "unavailable"
        state.model_reason = (
            "model_not_configured"
            if missing
            else str(error.details.get("reason") or error.code.value)
        )
    return state


def input_decision() -> ColumnElement[bool]:
    return (
        (transitions.c.scope_kind == "objective")
        & (transitions.c.scope_id == inputs.c.objective_id)
        & (transitions.c.cause_ref == inputs.c.id)
        & (transitions.c.action == "coordinate_input")
        & (transitions.c.input_revision == inputs.c.input_revision)
    )


def latest_decision() -> Join:
    return (
        objectives.outerjoin(
            inputs,
            (inputs.c.objective_id == objectives.c.id)
            & (inputs.c.input_revision == objectives.c.input_revision)
            & (inputs.c.issuer_kind == "user"),
        )
        .outerjoin(transitions, input_decision())
        .outerjoin(jobs, jobs.c.id == transitions.c.job_id)
    )


def input_decisions() -> Join:
    return inputs.outerjoin(transitions, input_decision()).outerjoin(
        jobs, jobs.c.id == transitions.c.job_id
    )


def planning_fields(view: PlanView) -> tuple[ColumnElement[Any], ...]:
    proposed = transitions.c.status == "proposed"
    snapshot = jobs.c.snapshot_json
    return (
        transitions.c.input_revision.label("planning_revision"),
        transitions.c.status,
        transitions.c.reason,
        transitions.c.job_id,
        transitions.c.coordinator_binding_snapshot["model_ref"].as_string().label("planning_model"),
        transitions.c.coordinator_binding_snapshot["provider_name"]
        .as_string()
        .label("provider_name"),
        case(
            (
                proposed
                & (
                    func.json_type(transitions.c.coordinator_binding_snapshot, "$.fallbacks")
                    == "array"
                ),
                func.json_extract(snapshot, "$.result.fallback", type_=JSON),
            )
        ).label("planning_fallback"),
        jobs.c.status.label("job_status"),
        jobs.c.updated_at.label("job_updated_at"),
        (
            case((proposed, func.json_extract(snapshot, "$.result.plan", type_=JSON)))
            if view == "full"
            else null()
        ).label("plan"),
        (
            case(
                (
                    proposed,
                    select(plan_headings.c.summary)
                    .where(plan_headings.c.id == transitions.c.job_id)
                    .correlate(transitions)
                    .scalar_subquery(),
                )
            )
            if view == "summary"
            else null()
        ).label("plan_summary"),
        case(
            (
                (transitions.c.status == "pending")
                & jobs.c.status.in_(("failed", "recovery_required", "cancelled")),
                func.json_extract(snapshot, "$.diagnostics[0].code", type_=String),
            )
        ).label("failure"),
    )


def planning_receipt(row: RowMapping) -> HyperPlanningReceipt | None:
    status, reason = row["status"], row["reason"]
    fallback = row["planning_fallback"]
    if row["planning_model"] is None and status != "blocked":
        return None
    if status == "pending":
        if row["job_status"] in {"failed", "recovery_required", "cancelled"}:
            status, reason = "blocked", row["failure"] or "coordination_interrupted"
        else:
            status = "planning" if row["job_status"] == "running" else "queued"
    return HyperPlanningReceipt(
        input_revision=row["planning_revision"],
        status=status,
        reason=reason,
        job_id=row["job_id"],
        model_ref=fallback["model_ref"] if fallback else row["planning_model"],
        provider_name=fallback["provider_name"] if fallback else row["provider_name"],
        fallback=fallback,
        responded_at=(
            row["job_updated_at"]
            if status == "proposed" and row["job_status"] == "succeeded"
            else None
        ),
        plan=row["plan"] if status == "proposed" else None,
        summary=row["plan_summary"] if status == "proposed" else None,
    )


def include_saved_plan(result: MutationResult) -> ColumnElement[str] | None:
    """Store the complete accepted receipt using the plan already validated by the job writer."""
    receipt = result.body.get("planning")
    if not isinstance(receipt, dict) or receipt.get("status") != "proposed":
        return None
    job = receipt.get("job_id")
    if not isinstance(job, str):
        return None
    original = (
        select(func.json_extract(jobs.c.snapshot_json, "$.result.plan"))
        .where(jobs.c.id == job, jobs.c.kind == "hyper_coordination")
        .scalar_subquery()
    )
    return func.json_set(
        result.model_dump_json(), "$.body.planning.plan", func.json(original), type_=String
    )


class PlanningJournal:
    def __init__(
        self,
        database: Database,
        jobs: JobService,
        load_models: LoadUserModels,
        targets: TargetJournal,
        shared_limit: int,
        registrations: WorkspaceRegistrationJournal,
    ) -> None:
        self.database, self.jobs, self.load_models = database, jobs, load_models
        self.targets = targets
        self.shared_limit = shared_limit
        self.registrations = registrations

    async def inspect_project_directories(
        self,
        plan: HyperPlan,
        source: PlanningInput,
        epoch: str,
        hints: dict[str, list[HyperWorkspaceSummary]],
    ) -> dict[str, DirectoryInspection]:
        command = project_directory_clause(source.work)
        references = dict.fromkeys((p.workspace_reference or "").strip() for p in plan.proposals)
        captured = {}
        for ref in references:
            if not ref or not command and not Path(ref).is_absolute():
                continue
            selected = self.targets.policy.exact(ref, hints.get(ref, []))
            if (
                selected
                and (command is None or selected[1] == "path")
                and self.targets.policy.mentioned(ref, source.work, identity=True)
            ):
                continue
            inspection = await self.registrations.inspect_project(
                epoch, source.input_id, source.work, ref, command
            )
            if inspection is not None:
                captured[ref] = inspection
        return captured

    async def workspace_policy(self, workspace: str) -> HyperWorkspacePolicy:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await read_policy(connection, workspace)

    async def update_workspace_policy(
        self, workspace: str, body: HyperWorkspacePolicyPatch, key: str, version: int
    ) -> MutationResult:
        return await update_policy(self.database, workspace, body, key, version)

    async def state(self) -> HyperState:
        lookup = await self.load_models()
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            config, revision = await selection(connection)
            epoch = await database_epoch(connection)
            capacity = await execution_capacity(
                connection, self.shared_limit, config.max_active_work_items
            )
        state = state_for(epoch, config, revision, lookup)
        state.capacity = capacity
        state.startup_recovery = self.database.startup_recovery
        return state

    async def configure(self, body: HyperModelPatch, key: str, version: int) -> MutationResult:
        lookup: ModelLookup
        new_provider: str | None = None

        async def prepare() -> None:
            nonlocal lookup, new_provider
            lookup = await self.load_models()
            if body.coordinator_model_ref is not None:
                new_provider = lookup(body.coordinator_model_ref).provider_resource_id

        async def save(tx: Transaction) -> MutationResult:
            config, current = await selection(tx.connection)
            if current != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The coordinator setting changed.", 412
                )
            changed = config.model_copy()
            if body.enabled is not None and body.enabled != config.enabled:
                changed.enabled = body.enabled
                if not changed.enabled:
                    changed.activation_epoch += 1
                    await self.jobs.suspend_coordination(tx)
                tx.may_unblock_jobs = True
            if "coordinator_model_ref" in body.model_fields_set:
                changed.model_ref, changed.provider_id = body.coordinator_model_ref, new_provider
            if body.dispatch_enabled is not None:
                changed.dispatch_enabled = body.dispatch_enabled
            if body.max_active_work_items is not None:
                changed.max_active_work_items = body.max_active_work_items
            if config != changed:
                value = changed.model_dump(mode="json")
                if current == 1:
                    current = 2
                    await tx.connection.execute(
                        insert(service_meta).values(
                            key=MODEL_SETTING, value_json=value, version=current
                        )
                    )
                else:
                    current = await tx.update_versioned(
                        service_meta,
                        MODEL_SETTING,
                        current,
                        {"value_json": value},
                        key_column="key",
                    )
                await tx.append_event(
                    EventDraft(
                        type="configuration.changed",
                        payload={
                            "resource_kind": "hyperagent",
                            "resource_id": "hyperagent",
                            "version": current,
                            "config_digest": content_digest(value),
                        },
                    )
                )
                tx.may_unblock_runs = True
                tx.may_enable_managed_work = changed.can_dispatch
            state = state_for(body.database_epoch, changed, current, lookup)
            state.capacity = await execution_capacity(
                tx.connection, self.shared_limit, changed.max_active_work_items
            )
            return MutationResult(
                status_code=200,
                body=state.model_dump(mode="json"),
                headers={"ETag": f'"{current}"'},
            )

        return await self.database.mutate(
            "PATCH",
            "/api/v1/hyperagent",
            key,
            body.model_dump(mode="json", exclude_unset=True),
            save,
            semantic_headers={"If-Match": f'"{version}"'},
            prepare=prepare,
            expected_database_epoch=body.database_epoch,
        )

    async def cancel_pending(
        self, tx: Transaction, objective_id: str, *, supersede: bool = False
    ) -> None:
        eligible = transitions.c.status == "pending"
        queued_reviews = await tx.connection.scalars(
            select(inquiries.c.job_id)
            .join(jobs, jobs.c.id == inquiries.c.job_id)
            .where(
                inquiries.c.objective_id == objective_id,
                inquiries.c.status == "queued",
                jobs.c.status.in_(("queued", "running", "waiting_approval")),
            )
        )
        for review_job in queued_reviews:
            await self.jobs.request_cancel(tx, review_job)
        if supersede:
            eligible |= (transitions.c.status == "held") & (transitions.c.reason == "paused")
        pending = (
            (
                await tx.connection.execute(
                    select(transitions.c.id, transitions.c.cause_ref, transitions.c.job_id).where(
                        transitions.c.objective_id == objective_id,
                        transitions.c.action == "coordinate_input",
                        eligible,
                        transitions.c.coordinator_binding_snapshot["model_ref"]
                        .as_string()
                        .is_not(None),
                    )
                )
            )
            .mappings()
            .all()
        )
        for row in pending:
            if row["job_id"]:
                await self.jobs.request_cancel(tx, row["job_id"])
            if supersede:
                await self.record_state(tx, row, "superseded", "newer_input")

    async def admit(
        self, tx: Transaction, transition_id: str, lookup: ModelLookup, *, held: bool
    ) -> None:
        decision = (
            (
                await tx.connection.execute(
                    select(transitions).where(transitions.c.id == transition_id)
                )
            )
            .mappings()
            .one()
        )
        try:
            config, revision = await selection(tx.connection)
            frozen = frozen_model(config, revision, lookup)
        except ServiceError as error:
            if not held:
                await self.record_state(tx, decision, "blocked", error.code.value)
            return
        await tx.connection.execute(
            update(transitions)
            .where(transitions.c.id == transition_id)
            .values(coordinator_binding_snapshot=frozen.model_dump(mode="json"))
        )
        source = (
            await tx.connection.execute(
                select(inputs.c.execution_settings, inputs.c.control_epoch, inputs.c.text).where(
                    inputs.c.id == decision["cause_ref"], inputs.c.issuer_kind == "user"
                )
            )
        ).one()
        now = utc_now().isoformat()
        reporting = await reporting_records(
            tx.connection, decision["objective_id"], [decision["cause_ref"]]
        )
        scoped = await capture_receiver_settings(
            tx.connection,
            decision["objective_id"],
            decision["cause_ref"],
            decision["input_revision"],
            decision["database_epoch"],
            work_from_record(source.text, reporting.get(decision["cause_ref"])),
            lookup,
            frozen.routes,
            now,
        )
        if config.can_dispatch:
            preferences = source.execution_settings or {}
            request = reporting.get(decision["cause_ref"], {}).get("request", {})
            ceiling: PermissionLevel = preferences.get("permission_level") or "workspace_readonly"
            if readonly_synthesis(request.get("synthesis", [])):
                ceiling = "workspace_readonly"
            strategy = preferences.get("verification_strategy")
            if strategy is None and decision["input_revision"] > 1:
                strategy = await latest_verification_choice(
                    tx.connection,
                    decision["objective_id"],
                    decision["database_epoch"],
                    decision["input_revision"],
                )
            await issue_source_mandate(
                tx.connection,
                decision["objective_id"],
                decision["cause_ref"],
                routes=frozen.routes,
                permission=ceiling,
                receiver_settings=scoped,
                strategy=strategy,
                control_epoch=source.control_epoch,
                now=now,
            )
        if not held:
            await self.queue(tx, decision)

    async def queue(self, tx: Transaction, decision: RowMapping) -> None:
        objective = (
            await tx.connection.execute(
                select(objectives.c.control_epoch, objectives.c.context_epoch).where(
                    objectives.c.id == decision["objective_id"]
                )
            )
        ).one()
        queued = await self.jobs.enqueue_in_transaction(
            tx,
            "hyper_coordination",
            {
                "objective_id": decision["objective_id"],
                "transition_id": decision["id"],
                "input_revision": decision["input_revision"],
                "database_epoch": decision["database_epoch"],
                "control_epoch": objective.control_epoch,
                "context_epoch": objective.context_epoch,
            },
            recovery_policy="restart",
        )
        await tx.connection.execute(
            update(transitions)
            .where(transitions.c.id == decision["id"])
            .values(job_id=queued.body["job_id"])
        )

    async def resume_latest(
        self, tx: Transaction, objective_id: str, revision: int, lookup: ModelLookup
    ) -> None:
        decision = (
            (
                await tx.connection.execute(
                    select(transitions).where(
                        transitions.c.objective_id == objective_id,
                        transitions.c.action == "coordinate_input",
                        transitions.c.input_revision == revision,
                        transitions.c.status == "pending",
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if not decision:
            decision = await batch_plan_recovery.recoverable_batch(tx, objective_id, revision)
            if decision is None:
                return
            await self.record_state(tx, decision, "pending", None)
        if not decision["coordinator_binding_snapshot"]:
            await self.record_state(tx, decision, "blocked", "model_unavailable_at_intake")
        elif decision["job_id"]:
            await self.queue(tx, decision)
        else:
            # A message written during pause has a source grant, but no accepted job yet.
            allowed = FrozenCoordinationModel.model_validate(
                decision["coordinator_binding_snapshot"]
            )
            try:
                config, version = await selection(tx.connection)
                candidate = frozen_model(config, version, lookup)
            except ServiceError as error:
                await self.record_state(
                    tx, decision, "blocked", str(error.details.get("reason") or error.code.value)
                )
                return
            grants = allowed.coordination_routes.items()
            if not candidate.routes.items() <= grants:
                await self.record_state(tx, decision, "blocked", "required_source_route_denied")
                return
            candidate.fallbacks = tuple(
                r for r in candidate.fallbacks if r.routes.items() <= grants
            )
            if candidate.index_route != allowed.index_route:
                candidate.index_route = None
            await tx.connection.execute(
                update(transitions)
                .where(transitions.c.id == decision["id"])
                .values(coordinator_binding_snapshot=candidate.model_dump(mode="json"))
            )
            await self.queue(tx, decision)

    async def current(self, connection: AsyncConnection, lease: JobLease) -> RowMapping | None:
        p = lease.payload
        same_database = (
            select(service_meta.c.key)
            .where(
                service_meta.c.key == "event_epoch",
                func.json_extract(service_meta.c.value_json, "$") == p["database_epoch"],
            )
            .exists()
        )
        return (
            (
                await connection.execute(
                    select(transitions)
                    .join(objectives, objectives.c.id == transitions.c.objective_id)
                    .join(jobs, jobs.c.id == transitions.c.job_id)
                    .where(
                        jobs.c.status == "running",
                        jobs.c.worker_token == lease.token,
                        transitions.c.id == p["transition_id"],
                        transitions.c.job_id == lease.job.id,
                        transitions.c.status == "pending",
                        transitions.c.database_epoch == p["database_epoch"],
                        objectives.c.id == p["objective_id"],
                        objectives.c.intent == "active",
                        objectives.c.review_required.is_(False),
                        objectives.c.input_revision == p["input_revision"],
                        objectives.c.control_epoch == p["control_epoch"],
                        objectives.c.context_epoch == p["context_epoch"],
                        same_database,
                    )
                )
            )
            .mappings()
            .one_or_none()
        )

    async def sources(self, lease: JobLease) -> tuple[FrozenCoordinationModel, list[PlanningInput]]:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            decision = await self.current(connection, lease)
            if decision is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The coordination decision is stale.", 409
                )
            rows = await connection.execute(
                select(
                    inputs.c.id,
                    inputs.c.input_revision,
                    inputs.c.text,
                    inputs.c.content_digest,
                    transitions.c.coordinator_binding_snapshot,
                )
                .select_from(inputs.join(transitions, input_decision()))
                .where(
                    inputs.c.objective_id == decision["objective_id"],
                    inputs.c.issuer_kind == "user",
                    inputs.c.input_revision <= decision["input_revision"],
                    inputs.c.request_epoch == decision["database_epoch"],
                    inputs.c.input_revision >= restore_input_floor(decision["objective_id"]),
                )
                .order_by(inputs.c.input_revision)
            )
            sources = rows.all()
            reporting = await reporting_records(
                connection, decision["objective_id"], [r.id for r in sources]
            )
            if any(content_digest(row.text) != row.content_digest for row in sources):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The original instruction changed.",
                    409,
                    details={"reason": "coordination_source_changed"},
                )
            rules = await original_rules(connection, [r.id for r in sources], active_only=True)
            return FrozenCoordinationModel.model_validate(
                decision["coordinator_binding_snapshot"]
            ), [
                PlanningInput(
                    r.id,
                    r.input_revision,
                    r.text,
                    FrozenCoordinationModel.model_validate(r.coordinator_binding_snapshot)
                    if r.coordinator_binding_snapshot
                    else None,
                    planning_designations(
                        [
                            rule.model_dump(include=set(HyperFileHandoff.model_fields))
                            for rule in rules.get(r.id, [])
                        ]
                    ),
                    tuple(rules.get(r.id, ())),
                    work_from_record(r.text, reporting[r.id]) if r.id in reporting else None,
                )
                for r in sources
            ]

    async def require_current(
        self,
        lease: JobLease,
        files: tuple[tuple[str, int], ...] | None,
        route: CoordinationRoute,
        memories: Sequence[HyperContextSource],
    ) -> None:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            row = await self.current(connection, lease)
            if row is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The coordination decision is stale.", 409
                )
            if files is not None and not await files_current(connection, row["cause_ref"], files):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The authorized file selection changed.",
                    409,
                    details={"reason": "coordination_source_changed"},
                )
            await require_memories(connection, memories, route)

    async def record_state(
        self, tx: Transaction, decision: RowMapping, state: str, reason: str | None
    ) -> None:
        now = utc_now().isoformat()
        if state in ("proposed", "blocked"):
            await received_reply(
                tx.connection, decision["objective_id"], "reply-" + decision["cause_ref"], now
            )
        await tx.connection.execute(
            update(inputs).where(inputs.c.id == decision["cause_ref"]).values(delivery_state=state)
        )
        await tx.connection.execute(
            update(transitions)
            .where(transitions.c.id == decision["id"])
            .values(status=state, reason=reason, updated_at=now, version=transitions.c.version + 1)
        )

    async def publish(self, tx: Transaction, lease: JobLease, result: JobResult) -> None:
        assert isinstance(result, HyperCoordinationJobResult)
        decision = await self.current(tx.connection, lease)
        if not decision:
            result.plan, result.reason = None, "superseded"
            return
        if (
            result.plan
            and result._file_versions is not None
            and not await files_current(tx.connection, decision["cause_ref"], result._file_versions)
        ):
            result.plan, result.reason = None, "coordination_source_changed"
        if result.plan and result._memory_sources:
            try:
                for provider, endpoint in result._memory_routes.items():
                    await require_memories(
                        tx.connection, result._memory_sources, CoordinationRoute(provider, endpoint)
                    )
            except ServiceError as error:
                result.plan, result.reason = None, str(error.details["reason"])
        if result.reason == "coordination_memory_changed":
            await self.queue(tx, decision)
            return
        native = NativeRecipients()
        if result.plan and (
            pins := await native_bindings.for_input(tx.connection, decision["cause_ref"])
        ):
            original = await tx.connection.scalar(
                select(inputs.c.text).where(inputs.c.id == decision["cause_ref"])
            )
            recorded = await reporting_records(
                tx.connection, decision["objective_id"], [decision["cause_ref"]]
            )
            resolved = (
                native_recipients(
                    work_from_record(original, recorded.get(decision["cause_ref"])),
                    decision["input_revision"],
                    result.plan,
                    pins,
                )
                if original is not None
                else None
            )
            if resolved is None:
                result.plan, result.reason = None, "native_recipient_unclear"
            else:
                native = resolved
        if (
            result.plan
            and decision["input_revision"] > 1
            and not await native_bindings.keep_pending(
                tx.connection, decision["objective_id"], result.plan, native, self.targets.policy
            )
        ):
            result.plan, result.reason = None, "native_recipient_unclear"
        if result.plan and await allocates_replaced_work(
            tx.connection,
            decision["objective_id"],
            decision["input_revision"],
            result.plan.source_assignments or [],
        ):
            result.plan, result.reason = None, "source_requirement_replaced"
        added_requirement, retained = (
            await self.targets.from_plan(
                tx,
                decision,
                result.plan,
                result._directory_hints,
                result._project_directories,
                native,
            )
            if result.plan
            else (False, {})
        )
        if result.plan and result._project_directories:
            await link_directories(tx, decision, result._project_directories, self.registrations)
        if result.plan and (result.plan.source_assignments or native.passages):
            await assign_sources(
                tx.connection,
                result.objective_id,
                decision["input_revision"],
                result.plan.source_assignments or [],
                native.passages,
                retained=retained,
            )
            added_requirement = True
        if result.plan:
            await tx.connection.execute(
                update(conversation_turns)
                .where(conversation_turns.c.input_id == decision["cause_ref"])
                .values(proposal=None)
            )
            if decision["input_revision"] > 1:
                now = utc_now().isoformat()
                if await retain_file_directions(
                    tx.connection,
                    decision,
                    next((p.revision for p in retained.values()), None),
                    {p.item for p in retained.values()},
                    now,
                ):
                    await attach_publications(
                        tx.connection, result.objective_id, decision["input_revision"]
                    )
                    await refresh_readiness(
                        tx.connection, result.objective_id, decision["input_revision"]
                    )
                await retain_deliveries(
                    tx.connection, result.objective_id, decision["input_revision"], retained, now
                )
                await control_deliveries(
                    tx.connection,
                    result.objective_id,
                    "supersede",
                    now,
                    before_plan=decision["input_revision"],
                )
                await activate_deferred(
                    tx.connection,
                    result.objective_id,
                    decision["input_revision"],
                    now,
                )
            await bind_receiver_settings(
                tx.connection, decision["cause_ref"], decision["input_revision"]
            )
        await self.record_state(
            tx, decision, "proposed" if result.plan else "blocked", result.reason
        )
        if native_work := {index: p for index, p in retained.items() if p.native}:
            await continue_native_work(tx, decision, native_work)
        if result.plan:
            tx.may_unblock_runs = True
        version = await tx.connection.scalar(
            update(objectives)
            .where(objectives.c.id == result.objective_id)
            .values(
                version=objectives.c.version + 1,
                updated_at=utc_now().isoformat(),
                requirements_revision=objectives.c.requirements_revision + int(added_requirement),
            )
            .returning(objectives.c.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={
                    "objective_id": result.objective_id,
                    "version": version,
                    "plan_available": bool(result.plan),
                },
            )
        )
