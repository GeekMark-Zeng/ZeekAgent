"""Atomic intake, query and control of user-owned coordination objectives."""

from functools import partial
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import case, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.coordination_memories import explicit_preference
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_context import (
    HyperContextInputPassages,
    HyperContextSources,
    HyperObjectiveContext,
)
from zeekagent.domain.hyper_handoffs import HyperFileHandoff, HyperFileHandoffState
from zeekagent.domain.hyper_inquiries import (
    READ_ONLY_STATES,
    HyperInquiryReceipt,
    HyperProgressSnapshot,
    HyperReportReference,
    inquiry_kind,
)
from zeekagent.domain.hyper_native_reference import NativeReference
from zeekagent.domain.hyper_objectives import (
    HyperConversation,
    HyperConversationPage,
    HyperDeliveryOutcomePage,
    HyperEpochRequest,
    HyperInputPage,
    HyperInputSubmit,
    HyperInputSummary,
    HyperIntent,
    HyperObjectiveDetail,
    HyperObjectivePage,
)
from zeekagent.domain.hyper_optional import optional_ranges
from zeekagent.domain.hyper_planning import PlanView
from zeekagent.domain.hyper_profile_commands import alias_command
from zeekagent.domain.hyper_replacements import requested_replacements
from zeekagent.domain.hyper_reporting import project_ranges, project_text, report_passages
from zeekagent.domain.hyper_requirements import HyperRequirementPage
from zeekagent.domain.hyper_restore import (
    HyperRestoreDecision,
    HyperRestoreReview,
    HyperResumeRequest,
)
from zeekagent.domain.hyper_source_text import (
    execution_addresses,
    objective_title,
)
from zeekagent.domain.hyper_target_exclusions import explicitly_excluded, workspace_exclusions
from zeekagent.domain.hyper_workspace_registration import directory_instruction
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import (
    canonical_json,
    content_digest,
    new_id,
    sha256_hex,
    utc_now,
)
from zeekagent.modules.contracts.api.coordinator_models import ModelLookup
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.internal.application.coordination_memories import (
    CoordinationMemoryJournal,
)
from zeekagent.modules.storage.internal.persistence.hyperagent import (
    addressed_settings,
    adoptions,
    conversations,
    delivery_reporting,
    native_bindings,
    optional_sources,
    plan_extensions,
    session_destinations,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.chat_turns import DelegatedTurn
from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
    historical_completions,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.context_control import clear_context
from zeekagent.modules.storage.internal.persistence.hyperagent.context_journal import (
    context_page,
    source_page,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.context_passages import (
    input_passages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_outcomes import outcome_page
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import (
    ADDRESSED,
    addressed_recipients,
    control_deliveries,
    delivery_rows,
    latest_input,
    queue_recipients,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_references import (
    ExecutionOwner,
    execution_owner,
    global_execution_goal,
    original_selection,
    record_global_route,
    same_result,
    unavailable,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_rules import (
    original_rules,
    record_rules,
    release_file_pins,
    rule_rows,
    supersede_rules,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.inquiries import (
    inquiry_receipts,
    progress_snapshot,
    record_inquiry,
    record_local_input,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.objective_details import (
    control_receipt,
    has_reviewed_tasks,
    missing,
    objective_detail,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.planning import (
    PlanningJournal,
    frozen_model,
    include_saved_plan,
    input_decisions,
    planning_fields,
    planning_receipt,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.profile_commands import apply_alias
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_settings import (
    capture_receiver_settings,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.reference_recovery import (
    ReferenceInventory,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.registration_history import (
    registration_history,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    ReviewedRoot,
    VerifyRoot,
    admission_roots,
    record_admission,
    verify_review_roots,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    conflict as restore_conflict,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_reviews import (
    read_review,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.review_jobs import admit_review
from zeekagent.modules.storage.internal.persistence.hyperagent.review_materials import (
    review_materials,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import (
    require_activation,
    selection,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    issue_source_mandate,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_inputs import (
    ROOT,
    InputPreparation,
    previous_submission,
    receipt,
    record_source,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_replacements import (
    ReplacementScope,
    record_replacements,
    replacement_records,
    resolve_replacements,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_requirements import (
    requirement_page,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    conversation_turns,
    inputs,
    objectives,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import (
    current_alias_cutoff,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.task_queue import WorkItemQueue
from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import (
    retain_deferred_tasks,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.workspace_registration import (
    PreparedDirectory,
    WorkspaceRegistrationJournal,
)
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)

CONTROL_INTENT: dict[str, HyperIntent] = {"pause": "paused", "resume": "active", "stop": "stopped"}


class ObjectiveJournal:
    async def restore_review(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperRestoreReview:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await read_review(conn, identity, limit, cursor)

    def __init__(
        self,
        database: Database,
        target_policy: TargetSelection,
        task_queue: WorkItemQueue,
        planning: PlanningJournal | None = None,
        preferences: CoordinationMemoryJournal | None = None,
        verify_root: VerifyRoot | None = None,
        *,
        registrations: WorkspaceRegistrationJournal | None = None,
    ):
        self.database = database
        self.planning = planning
        self.preferences = preferences
        self.verify_root = verify_root
        self.registrations = registrations
        self.target_policy = target_policy
        self.task_queue = task_queue
        self._input_preparation = InputPreparation()
        self.reference_inventory = ReferenceInventory(database)
        self.settings_control: addressed_settings.SettingsControl | None = None

    async def epoch(self) -> str:
        async with self.database.engine.connect() as connection:
            return await database_epoch(connection)

    async def context(
        self, identity: str, decision: str | None, limit: int, cursor: str | None
    ) -> HyperObjectiveContext:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await context_page(connection, identity, decision, limit, cursor)

    async def context_sources(
        self, identity: str, receipt: str, limit: int, cursor: str | None
    ) -> HyperContextSources:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await source_page(connection, identity, receipt, limit, cursor)

    async def context_input_passages(
        self, identity: str, receipt: str, source: str, limit: int, cursor: str | None
    ) -> HyperContextInputPassages:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await input_passages(connection, identity, receipt, source, limit, cursor)

    async def clear_context(
        self, identity: str, body: HyperEpochRequest, key: str, version: int
    ) -> MutationResult:
        return await clear_context(self.database, identity, body, key, version)

    async def get(self, identity: str, plan_view: PlanView = "full") -> HyperObjectiveDetail:
        await self.reference_inventory.ensure(identity)
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await objective_detail(connection, identity, plan_view=plan_view)

    async def progress(self, identity: str) -> HyperProgressSnapshot:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await progress_snapshot(connection, identity, self.task_queue)

    async def delivery_outcomes(
        self, identity: str, delivery: str, limit: int, cursor: str | None
    ) -> HyperDeliveryOutcomePage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await outcome_page(conn, identity, delivery, limit, cursor)

    async def source_requirements(
        self, identity: str, limit: int, cursor: str | None
    ) -> HyperRequirementPage:
        await self.reference_inventory.ensure(identity)
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            return await requirement_page(connection, identity, limit, cursor)

    async def list(
        self, limit: int, cursor: str | None, conversation: str | None = None
    ) -> HyperObjectivePage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await conversations.objective_page(conn, limit, cursor, conversation)

    async def conversations(self, limit: int, cursor: str | None) -> HyperConversationPage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await conversations.chat_page(conn, limit, cursor)

    async def conversation(self, identity: str) -> HyperConversation:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await conversations.get_chat(conn, identity)

    async def review(self, identity: str, review_id: str) -> HyperInquiryReceipt:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            result = (await inquiry_receipts(conn, identity, [review_id])).get(review_id)
            if not result or result.kind != "review":
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Workspace report analysis not found.", 404
                )
            return result

    async def history(
        self,
        identity: str,
        limit: int,
        cursor: str | None,
        revision: int | None = None,
        plan_view: PlanView = "full",
    ) -> HyperInputPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            if not await connection.scalar(
                select(objectives.c.id).where(objectives.c.id == identity)
            ):
                raise missing()
            scope = await DirectoryCursor.for_query(
                connection,
                "objective_inputs",
                identity if revision is None else canonical_json([identity, revision]),
            )
            fields = [
                name
                for name in HyperInputSummary.model_fields
                if name
                not in {
                    "planning",
                    "file_handoffs",
                    "completions",
                    "deliveries",
                    "setting_changes",
                    "reporting",
                    "inquiry",
                    "workspace_registrations",
                    "additional_targets_plan_revision",
                    "reply_to",
                }
            ]
            statement = (
                select(
                    *(inputs.c[name] for name in fields),
                    select(conversation_turns.c.body["reply_to"])
                    .where(conversation_turns.c.input_id == inputs.c.id)
                    .correlate(inputs)
                    .scalar_subquery()
                    .label("reply_to"),
                    *planning_fields(plan_view),
                    case(
                        (
                            inputs.c.delivery_state == ADDRESSED,
                            plan_extensions.extension_plan(inputs),
                        )
                    ).label("additional_targets_plan_revision"),
                )
                .select_from(input_decisions())
                .where(
                    inputs.c.objective_id == identity,
                    inputs.c.issuer_kind == "user",
                )
            )
            if revision is not None:
                statement = statement.where(inputs.c.input_revision == revision)
            if cursor:
                statement = statement.where(inputs.c.input_revision < int(scope.after(cursor)))
            rows = (
                (
                    await connection.execute(
                        statement.order_by(inputs.c.input_revision.desc()).limit(limit + 1)
                    )
                )
                .mappings()
                .all()
            )
            rules = await original_rules(connection, [row.id for row in rows[:limit]])
            directories = await registration_history(
                connection, identity, [row.id for row in rows[:limit]]
            )
            readbacks = await inquiry_receipts(
                connection,
                identity,
                [row.id for row in rows[:limit] if row.delivery_state in READ_ONLY_STATES],
            )
            deliveries = await delivery_rows(
                connection,
                identity,
                [row.id for row in rows[:limit] if row.delivery_state == ADDRESSED],
                [
                    row.id
                    for row in rows[:limit]
                    if row.delivery_state == "proposed" and row.input_revision > 1
                ],
            )
            changes = await addressed_settings.settings_history(
                connection,
                identity,
                [
                    row.id
                    for row in rows[:limit]
                    if row.delivery_state in (ADDRESSED, addressed_settings.CONFIGURED)
                ],
            )
            notices = await historical_completions(
                connection, identity, [row.input_revision for row in rows[:limit]]
            )
            reporting = await delivery_reporting.reporting_records(
                connection, identity, [row.id for row in rows[:limit]]
            )
        items = [
            HyperInputSummary.model_validate(
                {
                    **{name: row[name] for name in fields},
                    "reply_to": row.reply_to,
                    "planning": planning_receipt(row),
                    "file_handoffs": rules.get(row.id, []),
                    "workspace_registrations": directories.get(row.id, []),
                    "deliveries": deliveries.get(row.id, []),
                    "setting_changes": changes.get(row.id, []),
                    "reporting": reporting.get(row.id, {}).get("request"),
                    "additional_targets_plan_revision": row.additional_targets_plan_revision,
                    "completions": notices.get(row.input_revision, []),
                    "inquiry": readbacks.get(row.id),
                }
            )
            for row in rows[:limit]
        ]
        return HyperInputPage(
            items=items,
            next_cursor=scope.encode(str(items[-1].input_revision)) if len(rows) > limit else None,
        )

    async def submit(
        self,
        identity: str | None,
        body: HyperInputSubmit,
        key: str,
        *,
        conversation: str | None = None,
        new_conversation: bool = False,
        delegation: DelegatedTurn | None = None,
        reviewed: tuple[HyperRestoreDecision, int] | None = None,
        plan_view: PlanView = "full",
    ) -> MutationResult:
        if (identity and (conversation or new_conversation)) or (
            conversation is not None and new_conversation
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Choose one conversation for a new objective.", 422
            )
        digest = content_digest(body.text)
        reporting = report_passages(body.text)
        report_ranges = [(p.start, p.end) for p in reporting]
        work_text = project_text(body.text, report_ranges)
        optional = optional_ranges(work_text)
        corrections = requested_replacements(work_text) if identity and not reviewed else []
        correction_scope: ReplacementScope | None = None
        work_body = body.model_copy(update={"text": work_text}) if reporting else body
        report_only = bool(reporting and not work_text.strip())
        if report_only and (reviewed or body.file_handoffs):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Describe the work for this recovery or file handoff.",
                422,
            )
        settings = (
            body.execution_settings.model_dump(mode="json") if body.execution_settings else None
        )
        path = ROOT if identity is None else f"{ROOT}/{identity}/inputs"
        roots: tuple[ReviewedRoot, ...] = ()
        if reviewed:
            path = f"{ROOT}/{identity}/resume"
        chosen = body.continue_from
        addresses = list(execution_addresses(work_text))
        execution_refs = list(dict.fromkeys(ref for ref, _ in addresses))
        new_sessions = {ref for ref, fresh in addresses if fresh}
        if any(ref in new_sessions and not fresh for ref, fresh in addresses):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Name the original development to continue it alongside new work in the session.",
                409,
                details={"reason": "ambiguous_session_task"},
            )
        if chosen and chosen.id not in execution_refs:
            execution_refs.append(chosen.id)
        route_marker = "hroute_" + sha256_hex(key)
        lookup: ModelLookup | None = None
        command = (
            directory_instruction(work_text, standalone=True)
            if self.registrations and not body.file_handoffs and not chosen and not execution_refs
            else None
        )
        capture: PreparedDirectory | None = None
        profile_command = (
            alias_command(work_text)
            if settings is None and not body.file_handoffs and not chosen
            else None
        )
        kind = (
            inquiry_kind(work_text)
            if identity and settings is None and not body.file_handoffs and not chosen
            else None
        )
        span = (
            explicit_preference(work_text)
            if (
                self.preferences
                and settings is None
                and not body.file_handoffs
                and not chosen
                and not profile_command
            )
            else None
        )
        if span:
            execution_refs = []
            kind = None
        if reviewed and (span or kind or profile_command or command or execution_refs):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "Describe remaining work in a fresh coordination instruction.",
                422,
            )
        snapshot: HyperProgressSnapshot | None = None
        references: list[HyperReportReference] = []
        edits = addressed_settings.MessageEdits()

        async def locate(
            connection: AsyncConnection,
        ) -> tuple[str | None, dict[str, ExecutionOwner], dict[str, NativeReference], list[str]]:
            target = identity
            resolved: dict[str, ExecutionOwner] = {}
            native: dict[str, NativeReference] = {}
            for ref in execution_refs:
                if chosen and ref == chosen.id:
                    continue
                pin = (
                    await session_destinations.capture(connection, ref)
                    if ref in new_sessions
                    else await adoptions.capture_reference(connection, ref)
                )
                if pin:
                    workspace = pin.workspace
                    if explicitly_excluded(
                        workspace_exclusions(work_text),
                        workspace.id,
                        workspace.name,
                        workspace.root_path,
                        *workspace.aliases,
                    ):
                        raise unavailable()
                    native[ref] = pin
            managed = [ref for ref in execution_refs if ref not in native]
            if managed and (target is None or native):
                owner, resolved = await global_execution_goal(connection, managed)
                if identity is None and (conversation or new_conversation):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "This execution has an objective. "
                        "Open its original conversation to continue it.",
                        409,
                    )
                if target is not None and owner != target:
                    raise unavailable()
                target = owner
            if chosen:
                if chosen.id not in resolved:
                    resolved[chosen.id] = await execution_owner(
                        connection, chosen.id, objective=target
                    )
                live = resolved[chosen.id].result
                if not live or not same_result(live, chosen):
                    raise unavailable()
            return target, resolved, native, managed

        async def prepare() -> None:
            nonlocal lookup, snapshot, roots, capture, edits, correction_scope
            if report_only:
                return
            if not reviewed:
                async with self.database.engine.connect() as connection:
                    existing, _ = await previous_submission(connection, identity, key, route_marker)
                    if existing is None and conversation:
                        await conversations.require_chat(connection, conversation)
                if existing is not None:
                    # Only the commit path may replay the receipt or reject changed parameters.
                    return
            if identity and corrections:
                async with self.database.engine.connect() as connection:
                    await connection.exec_driver_sql("BEGIN")
                    correction_scope = await resolve_replacements(
                        connection, identity, body.database_epoch, corrections
                    )
            if command and self.registrations:
                capture = await self.registrations.prepare_command(identity, work_body, command)
                return
            if reviewed and identity:
                roots = await verify_review_roots(
                    self.database, identity, *reviewed, self.verify_root
                )
            if kind and identity:
                async with self.database.engine.connect() as connection:
                    await connection.exec_driver_sql("BEGIN")
                    snapshot = await progress_snapshot(connection, identity, self.task_queue)
                    if (
                        kind == "review"
                        and snapshot.intent == "active"
                        and not snapshot.review_required
                    ):
                        try:
                            selected = await review_materials(
                                connection, identity, snapshot.plan_revision, resolve_routes=False
                            )
                        except ServiceError as error:
                            if error.details.get("reason") != "coordination_source_unavailable":
                                raise
                        else:
                            references.extend(ref for ref, _ in selected.reports)
            if (
                self.planning
                and not profile_command
                and (kind is None or kind == "review" and references)
            ):
                try:
                    lookup = await self.planning.load_models()
                except ServiceError:
                    if not span:
                        raise
            if (
                lookup
                and self.settings_control
                and (identity or execution_refs)
                and not (
                    kind or span or profile_command or reviewed or body.file_handoffs or settings
                )
            ):
                edits = await addressed_settings.prepare_message(
                    self.database,
                    work_body,
                    lookup,
                    self.settings_control,
                    locate,
                )

        async def accept(tx: Transaction) -> MutationResult:
            connection = tx.connection
            existing, prior_route = await previous_submission(
                connection, identity, key, route_marker
            )
            if existing:
                if reviewed:
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "The input key belongs to another decision.",
                        409,
                    )
                recorded = (
                    await original_selection(connection, existing.id)
                    if existing.delivery_state == ADDRESSED
                    else None
                )
                if recorded is None and existing.delivery_state in (
                    ADDRESSED,
                    addressed_settings.CONFIGURED,
                ):
                    recorded = await addressed_settings.selected_source(
                        connection, existing.objective_id, existing.id
                    )
                if recorded is None and existing.delivery_state == delivery_reporting.REPORTING:
                    recorded = await delivery_reporting.selected_report(
                        connection, existing.objective_id, existing.id
                    )
                same_conversation = identity is not None or await conversations.same_creation(
                    connection,
                    existing["objective_id"],
                    conversation,
                    new_conversation,
                    routed=bool(prior_route),
                )
                if (
                    not same_conversation
                    or existing["request_epoch"] != body.database_epoch
                    or existing["content_digest"] != digest
                    or existing["execution_settings"] != settings
                    or bool(recorded) != bool(chosen)
                    or recorded
                    and chosen
                    and not same_result(recorded, chosen)
                    or (identity is None and not prior_route) != (existing["input_revision"] == 1)
                    or [
                        rule.model_dump(include=set(HyperFileHandoff.model_fields))
                        for rule in (await original_rules(connection, [existing["id"]])).get(
                            existing["id"], []
                        )
                    ]
                    != [rule.model_dump() for rule in body.file_handoffs]
                ):
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This input identity belongs to a different request.",
                        409,
                    )
                return receipt(
                    existing["objective_id"],
                    existing["id"],
                    existing["input_revision"],
                    existing["accepted_version"],
                )

            await require_activation(connection)
            now = utc_now().isoformat()
            if identity:
                await conversations.record_activity(connection, identity, now)
            if kind and identity and snapshot:
                source, revision, version = await record_inquiry(
                    tx, identity, body, key, kind, snapshot
                )
                if kind == "review":
                    await admit_review(
                        tx,
                        self.database,
                        identity,
                        snapshot,
                        lookup,
                        input_id=source,
                        references=references,
                    )
                return receipt(identity, source, revision, version)
            if reviewed and identity:
                if roots != await admission_roots(connection, identity, *reviewed):
                    raise restore_conflict("workspace_changed")
                if self.planning is None or lookup is None:
                    raise restore_conflict("coordinator_unavailable")
                config, config_version = await selection(connection)
                frozen_model(config, config_version, lookup)
                await connection.execute(
                    update(objectives)
                    .where(objectives.c.id == identity)
                    .values(
                        review_required=False,
                        intent="active",
                        context_epoch=objectives.c.context_epoch + 1,
                        control_epoch=objectives.c.control_epoch + 1,
                        requirements_revision=objectives.c.requirements_revision + 1,
                    )
                )
            target, resolved, native, managed_refs = await locate(connection)
            if edits.prepared and target is None:
                raise unavailable()
            if target and managed_refs:
                if identity is None and await connection.scalar(
                    select(inputs.c.id).where(
                        inputs.c.objective_id == target, inputs.c.client_request_id == key
                    )
                ):
                    raise ServiceError(
                        ErrorCode.IDEMPOTENCY_CONFLICT,
                        "This input identity is already in use.",
                        409,
                    )
            objective_id = target or new_id("objective")
            revision = version = control_epoch = 1
            hold_reason = None
            routed = {}
            work: addressed_settings.Recipients = {}
            settings_only = False
            changes = []
            plan_revision = 1
            if target is None:
                title_source = (
                    body.text if any(p.request.synthesis for p in reporting) else work_text.strip()
                )
                await connection.execute(
                    insert(objectives).values(
                        id=objective_id,
                        client_request_id=key,
                        title=objective_title(title_source or body.text),
                        input_revision=1,
                        requirements_revision=1,
                        version=1,
                        created_at=now,
                        updated_at=now,
                    )
                )
                await conversations.create_membership(
                    connection, objective_id, conversation, new_conversation, now
                )
            elif identity is None:
                await conversations.record_activity(connection, target, now)
            if report_only:
                source, revision, version = await delivery_reporting.accept_reporting(
                    tx, objective_id, body, key, reporting, new_goal=target is None
                )
                if identity is None and target:
                    await record_global_route(
                        connection,
                        route_marker,
                        objective_id,
                        source,
                        revision,
                        version,
                        body.database_epoch,
                        now,
                    )
                return receipt(objective_id, source, revision, version)
            if capture and self.registrations:
                source, revision, version = await self.registrations.record_command(
                    tx, objective_id, body, key, capture
                )
                if identity is None:
                    await tx.append_event(
                        EventDraft(
                            type="hyper.objective.changed",
                            payload={"objective_id": objective_id, "version": version},
                        )
                    )
                return receipt(objective_id, source, revision, version)
            if span and self.preferences:
                selected = None
                if lookup:
                    config, config_revision = await selection(connection)
                    try:
                        selected = frozen_model(config, config_revision, lookup)
                    except ServiceError:
                        # A preference saved without a model stays available to the local user.
                        pass
                source, revision, version = await record_local_input(
                    tx, objective_id, body, key, "coordination_preference"
                )
                await self.preferences.prepare_preference(
                    tx,
                    goal=objective_id,
                    source=source,
                    revision=revision,
                    original=body.text,
                    span=span,
                    epoch=body.database_epoch,
                    model=selected,
                )
                if target is None:
                    await tx.append_event(
                        EventDraft(
                            type="hyper.objective.changed",
                            payload={"objective_id": objective_id, "version": version},
                        )
                    )
                return receipt(objective_id, source, revision, version)
            if profile_command:
                changed = await apply_alias(tx, objective_id, profile_command, self.target_policy)
                source, revision, version = await record_local_input(
                    tx, objective_id, body, key, "workspace_profile", changed
                )
                if identity is None:
                    await tx.append_event(
                        EventDraft(
                            type="hyper.objective.changed",
                            payload={"objective_id": objective_id, "version": version},
                        )
                    )
                return receipt(objective_id, source, revision, version)
            if target is not None:
                row = (
                    (await connection.execute(select(objectives).where(objectives.c.id == target)))
                    .mappings()
                    .one_or_none()
                )
                if row is None:
                    raise missing()
                if row["intent"] == "stopped":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "This objective was stopped.", 409
                    )
                hold_reason = (
                    "recovery_review_required"
                    if row["review_required"]
                    else ("paused" if row["intent"] == "paused" else None)
                )
                plan_revision = row["input_revision"]
                latest = await connection.scalar(
                    select(latest_input(objective_id, include_inquiries=True))
                )
                revision = max(latest or 0, plan_revision) + 1
                if (
                    self.planning
                    and lookup
                    and settings is None
                    and not body.file_handoffs
                    and not reviewed
                ):
                    routed = await addressed_recipients(
                        connection,
                        row,
                        work_text,
                        resolved,
                        chosen,
                        native_references=frozenset(native),
                    )
                if managed_refs and not routed:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Identify the recipient of each requested action "
                        "before continuing this execution.",
                        409,
                        details={"reason": "execution_recipient_unclear"},
                    )
                work = edits.work(routed)
                if report_ranges:
                    work = {
                        owner: project_ranges(body.text, ranges, report_ranges)
                        for owner, ranges in work.items()
                    }
                settings_only = bool(routed and not work and not native)
                if corrections and not routed and not row["review_required"] and target == identity:
                    scope = correction_scope
                    if not scope or (scope.plan, scope.manifest) != (
                        plan_revision,
                        row["requirements_revision"],
                    ):
                        scope = await resolve_replacements(
                            connection,
                            target,
                            body.database_epoch,
                            corrections,
                            through=plan_revision,
                        )
                    if scope:
                        changes = scope.changes
                if not routed:
                    if body.file_handoffs:
                        await supersede_rules(connection, objective_id, now)
                    await control_deliveries(connection, objective_id, "supersede", now)
                    await connection.execute(
                        update(transitions)
                        .where(
                            transitions.c.objective_id == objective_id,
                            transitions.c.action == "restart_with_settings",
                            transitions.c.status == "pending",
                        )
                        .values(
                            status="held",
                            reason="source_revision_changed",
                            updated_at=now,
                            version=transitions.c.version + 1,
                        )
                    )
                control_epoch = row["control_epoch"]
                if row["closure"] == "completed" and not settings_only:
                    await retain_deferred_tasks(connection, objective_id, now)
                version = await tx.update_versioned(
                    objectives,
                    objective_id,
                    row["version"],
                    {
                        "input_revision": plan_revision if routed else revision,
                        "closure": row["closure"] if settings_only else "open",
                        "updated_at": now,
                        "requirements_revision": row["requirements_revision"]
                        + int((bool(routed) and not settings_only) or bool(changes)),
                    },
                )
                if self.planning and not row["review_required"] and not routed:
                    await self.planning.cancel_pending(tx, objective_id, supersede=True)
            input_id = new_id("hinput")
            if reviewed:
                await record_admission(
                    connection,
                    objective_id,
                    reviewed[0],
                    input_id,
                    revision,
                    reviewed[1],
                    body.database_epoch,
                    now,
                )
            await connection.execute(
                insert(inputs).values(
                    id=input_id,
                    objective_id=objective_id,
                    client_request_id=key,
                    request_epoch=body.database_epoch,
                    accepted_version=version,
                    input_revision=revision,
                    issuer_kind="user",
                    issuer_ref="local_user",
                    text=body.text,
                    content_digest=digest,
                    execution_settings=settings,
                    alias_cutoff=current_alias_cutoff(),
                    control_epoch=control_epoch,
                    delivery_state=(addressed_settings.CONFIGURED if settings_only else ADDRESSED)
                    if routed
                    else ("held" if hold_reason else "pending"),
                    created_at=now,
                )
            )
            if native:
                await native_bindings.record_input(
                    connection,
                    native,
                    objective_id,
                    input_id,
                    revision,
                    version,
                    body.database_epoch,
                    now,
                )
            await delivery_reporting.record_reporting(
                connection, objective_id, input_id, revision, body, reporting, now
            )
            if routed:
                assert self.planning and lookup
                await optional_sources.record_optional(connection, input_id, optional)
                config, config_revision = await selection(connection)
                if not config.can_dispatch or hold_reason == "recovery_review_required":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Review the objective and enable dispatch before addressing a work item.",
                        409,
                    )
                model = frozen_model(config, config_revision, lookup)
                restarting: frozenset[str] = frozenset()
                if edits.prepared:
                    assert self.settings_control
                    restarting = await edits.apply(
                        tx, self.settings_control, input_id, revision, now, chosen
                    )
                await queue_recipients(
                    connection,
                    work,
                    objective=objective_id,
                    source=input_id,
                    revision=revision,
                    plan_revision=plan_revision,
                    version=version,
                    text=body.text,
                    epoch=body.database_epoch,
                    parent_hold=hold_reason,
                    now=now,
                    routes=model.routes,
                    index_route=model.index_route.model_dump(mode="json")
                    if model.index_route
                    else None,
                    resolved=resolved,
                    selected=chosen,
                    restarting=restarting,
                    optional=optional,
                )
                if native:
                    await plan_extensions.record_extension(
                        connection,
                        objective_id,
                        input_id,
                        revision,
                        plan_revision,
                        body.database_epoch,
                        now,
                        model.index_route.model_dump(mode="json") if model.index_route else None,
                    )
                    scoped = await capture_receiver_settings(
                        connection,
                        objective_id,
                        input_id,
                        revision,
                        body.database_epoch,
                        work_text,
                        lookup,
                        model.routes,
                        now,
                    )
                    await issue_source_mandate(
                        connection,
                        objective_id,
                        input_id,
                        routes=model.routes,
                        permission="workspace_readonly",
                        receiver_settings=scoped,
                        control_epoch=control_epoch,
                        now=now,
                    )
                    await self.planning.targets.append_native(
                        tx, objective_id, input_id, plan_revision, native, now, optional=optional
                    )
                if identity is None:
                    await record_global_route(
                        connection,
                        route_marker,
                        objective_id,
                        input_id,
                        revision,
                        version,
                        body.database_epoch,
                        now,
                    )
                tx.may_unblock_runs = True
            else:
                await record_rules(connection, objective_id, input_id, body.file_handoffs, now)
                await record_source(
                    connection,
                    objective_id,
                    input_id,
                    revision,
                    work_text,
                    reporting=report_ranges,
                    optional=optional,
                    extra_boundaries=[
                        bound for edit in corrections for bound in (edit.start, edit.end)
                    ],
                )
                await record_replacements(
                    connection,
                    replacement_records(
                        objective_id, input_id, revision, body.database_epoch, digest, now, changes
                    ),
                )
                transition_id = new_id("transition")
                await connection.execute(
                    insert(transitions).values(
                        id=transition_id,
                        objective_id=objective_id,
                        scope_kind="objective",
                        scope_id=objective_id,
                        cause_ref=input_id,
                        expected_version=version,
                        input_revision=revision,
                        database_epoch=body.database_epoch,
                        action="coordinate_input",
                        status="held" if hold_reason else "pending",
                        reason=hold_reason,
                        created_at=now,
                        updated_at=now,
                    )
                )
                if self.planning and lookup and hold_reason != "recovery_review_required":
                    await self.planning.admit(
                        tx, transition_id, lookup, held=hold_reason is not None
                    )
            await tx.append_event(
                EventDraft(
                    type="hyper.input.changed",
                    payload={
                        "objective_id": objective_id,
                        "input_id": input_id,
                        "input_revision": revision,
                        "version": version,
                    },
                )
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": objective_id, "version": version},
                )
            )
            if reviewed:
                return await control_receipt(connection, objective_id, plan_view)
            return receipt(objective_id, input_id, revision, version)

        request: dict[str, JsonValue] = {
            "database_epoch": body.database_epoch,
            "content_digest": digest,
            "execution_settings": settings,
        }
        if conversation:
            request["conversation_id"] = conversation
        if new_conversation:
            request["new_conversation"] = True
        if delegation:
            request["conversation_turn"] = delegation.lease.payload["turn_id"]
        if reviewed:
            request["restore_review"] = reviewed[0].model_dump(
                mode="json", exclude={"remaining_instruction"}
            )
            if plan_view != "full":
                request["plan_view"] = plan_view
        if chosen:
            request["continue_from"] = chosen.model_dump(mode="json", exclude={"workspace_name"})
        if body.file_handoffs:
            request["file_handoffs"] = [rule.model_dump(mode="json") for rule in body.file_handoffs]
        async with self._input_preparation.for_request(path, body.database_epoch, key):
            result = await self.database.mutate(
                "POST",
                path,
                key,
                request,
                delegation.bind(accept, lambda: lookup) if delegation else accept,
                expected_database_epoch=body.database_epoch,
                semantic_headers={"If-Match": f'"{reviewed[1]}"'} if reviewed else None,
                prepare=prepare if self.planning or kind or command or corrections else None,
                response_projection=include_saved_plan
                if reviewed and plan_view == "full"
                else None,
            )
        if span and self.preferences:
            await self.preferences.settle()
        return result

    async def withdraw_file(
        self, identity: str, rule_id: str, body: HyperEpochRequest, key: str, version: int
    ) -> MutationResult:
        from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import (
            file_rules,
            granted_outputs,
        )
        from zeekagent.modules.storage.internal.persistence.hyperagent.tables import handoffs
        from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import (
            refresh_readiness,
        )

        async def withdraw(tx: Transaction) -> MutationResult:
            row = (
                (
                    await tx.connection.execute(
                        rule_rows.where(
                            file_rules.c.objective_id == identity, file_rules.c.id == rule_id
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "File designation not found.", 404)
            if row.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The file designation changed.", 412)
            state = HyperFileHandoffState.model_validate(
                {k: row[k] for k in HyperFileHandoffState.model_fields}
            )
            if state.status != "revoked":
                now = utc_now().isoformat()
                state.version = await tx.update_versioned(
                    file_rules, rule_id, version, {"status": "revoked", "updated_at": now}
                )
                state.status = "revoked"
                await release_file_pins(tx.connection, [rule_id])
                await tx.connection.execute(
                    update(handoffs)
                    .where(
                        handoffs.c.status == "active",
                        handoffs.c.id.in_(
                            select(granted_outputs.c.handoff_id).where(
                                granted_outputs.c.rule_id == rule_id
                            )
                        ),
                    )
                    .values(status="revoked", updated_at=now, version=handoffs.c.version + 1)
                )
                changed = (
                    await tx.connection.execute(
                        update(objectives)
                        .where(objectives.c.id == identity)
                        .values(updated_at=now, closure="open", version=objectives.c.version + 1)
                        .returning(objectives.c.input_revision, objectives.c.version)
                    )
                ).one()
                await refresh_readiness(tx.connection, identity, changed.input_revision)
                await tx.append_event(
                    EventDraft(
                        type="hyper.objective.changed",
                        payload={"objective_id": identity, "version": changed.version},
                    )
                )
                tx.may_unblock_runs = True
            return MutationResult(
                status_code=200,
                body=state.model_dump(mode="json"),
                headers={"ETag": f'"{state.version}"'},
            )

        return await self.database.mutate(
            "POST",
            f"{ROOT}/{identity}/file-handoffs/{rule_id}/withdraw",
            key,
            body.model_dump(mode="json"),
            withdraw,
            semantic_headers={"If-Match": f'"{version}"'},
            expected_database_epoch=body.database_epoch,
        )

    async def control(
        self,
        identity: str,
        action: Literal["pause", "resume", "stop"],
        body: HyperEpochRequest,
        key: str,
        version: int,
        plan_view: PlanView = "full",
    ) -> MutationResult:
        if action == "resume" and isinstance(body, HyperResumeRequest) and body.restore_review:
            if body.restore_review.task_id:
                from zeekagent.modules.storage.internal.persistence.hyperagent import (
                    restore_task_admission,
                )

                return await restore_task_admission.continue_task(
                    self.database,
                    self.planning,
                    self.verify_root,
                    partial(control_receipt, plan_view=plan_view),
                    identity,
                    body.database_epoch,
                    body.restore_review,
                    key,
                    version,
                    plan_view,
                )
            fresh = HyperInputSubmit(
                database_epoch=body.database_epoch, text=body.restore_review.remaining_instruction
            )
            return await self.submit(
                identity, fresh, key, reviewed=(body.restore_review, version), plan_view=plan_view
            )
        lookup: ModelLookup | None = None

        async def prepare_resume() -> None:
            nonlocal lookup
            assert self.planning is not None
            async with self.database.engine.connect() as conn:
                if await conn.scalar(
                    select(objectives.c.review_required).where(objectives.c.id == identity)
                ):
                    return
            lookup = await self.planning.load_models()

        async def change(tx: Transaction) -> MutationResult:
            connection = tx.connection
            if action == "resume":
                await require_activation(connection)
            resume_fields = (has_reviewed_tasks(identity),) if action == "resume" else ()
            detail = (
                await connection.execute(
                    select(
                        objectives.c.version,
                        objectives.c.intent,
                        objectives.c.control_epoch,
                        objectives.c.review_required,
                        *resume_fields,
                    ).where(objectives.c.id == identity)
                )
            ).one_or_none()
            if detail is None:
                raise missing()
            if detail.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT,
                    "The objective version changed.",
                    412,
                    details={"expected_version": version, "current_version": detail.version},
                )
            desired = CONTROL_INTENT[action]
            if (
                action == "resume"
                and detail.review_required
                and not (detail.has_reviewed_tasks and detail.intent == "paused")
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Review restored work before resuming.",
                    409,
                    details={"reason": "recovery_review_required"},
                )
            if detail.intent == "stopped" and action != "stop":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "This objective was stopped.", 409
                )
            if detail.intent != desired:
                now = utc_now().isoformat()
                next_version = await tx.update_versioned(
                    objectives,
                    identity,
                    version,
                    {
                        "intent": desired,
                        "control_epoch": detail.control_epoch + 1,
                        "updated_at": now,
                    },
                )
                if detail.review_required and action in ("pause", "resume"):
                    # Only current, individually accepted task receipts can pass the dispatch gate.
                    # The parent's planning jobs, old inputs and original mandates stay fenced.
                    tx.may_unblock_runs = True
                    await tx.append_event(
                        EventDraft(
                            type="hyper.objective.changed",
                            payload={
                                "objective_id": identity,
                                "version": next_version,
                                "intent": desired,
                            },
                        )
                    )
                    return await control_receipt(connection, identity, plan_view)
                if self.planning and action in {"pause", "stop"}:
                    await self.planning.cancel_pending(tx, identity)
                await control_deliveries(connection, identity, action, now)
                if action in {"pause", "stop"}:
                    await connection.execute(
                        update(transitions)
                        .where(
                            transitions.c.objective_id == identity,
                            transitions.c.action == "restart_with_settings",
                            transitions.c.status == "pending",
                        )
                        .values(
                            status="held",
                            reason="parent_control_changed",
                            lease_token=None,
                            updated_at=now,
                            version=transitions.c.version + 1,
                        )
                    )
                pending = (transitions.c.objective_id == identity) & (
                    transitions.c.action == "coordinate_input"
                )
                tx.may_unblock_runs = True
                if action == "resume":
                    pending &= (transitions.c.status == "held") & (transitions.c.reason == "paused")
                elif action == "pause":
                    pending &= transitions.c.status == "pending"
                else:
                    pending &= transitions.c.status.in_(("pending", "held"))
                delivery = {"pause": "held", "stop": "cancelled", "resume": "pending"}[action]
                reason = {"pause": "paused", "stop": "stopped", "resume": None}[action]
                await connection.execute(
                    update(inputs)
                    .where(
                        inputs.c.objective_id == identity,
                        inputs.c.id.in_(
                            select(transitions.c.cause_ref).where(
                                pending, transitions.c.action == "coordinate_input"
                            )
                        ),
                    )
                    .values(delivery_state=delivery)
                )
                await connection.execute(
                    update(transitions)
                    .where(pending)
                    .values(
                        status=delivery,
                        reason=reason,
                        expected_version=next_version,
                        updated_at=now,
                        version=transitions.c.version + 1,
                    )
                )
                if self.planning and action == "resume":
                    assert lookup is not None
                    plan_revision = (
                        await connection.execute(
                            select(objectives.c.input_revision).where(objectives.c.id == identity)
                        )
                    ).scalar_one()
                    await self.planning.resume_latest(tx, identity, plan_revision, lookup)
                await tx.append_event(
                    EventDraft(
                        type="hyper.objective.changed",
                        payload={
                            "objective_id": identity,
                            "version": next_version,
                            "intent": desired,
                        },
                    )
                )
            return await control_receipt(connection, identity, plan_view)

        return await self.database.mutate(
            "POST",
            f"{ROOT}/{identity}/{action}",
            key,
            {
                **body.model_dump(mode="json"),
                **({"plan_view": plan_view} if plan_view != "full" else {}),
            },
            change,
            semantic_headers={"If-Match": f'"{version}"'},
            expected_database_epoch=body.database_epoch,
            prepare=prepare_resume if self.planning and action == "resume" else None,
            response_projection=include_saved_plan if plan_view == "full" else None,
        )
