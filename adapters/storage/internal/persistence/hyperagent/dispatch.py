"""Reserve a ready responsibility and bind its first native execution atomically."""

from dataclasses import dataclass

from sqlalchemy import and_, insert, null, or_, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    workspace_binding_revision,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent import (
    adoptions,
    session_destinations,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.copy_blockers import (
    sync_copy_blocker,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    goal_reporting,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch_candidates import (
    eligible as _eligible,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch_candidates import (
    reserved as _reserved,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch_order import (
    has_ready_work,
    next_dispatch,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_routes import (
    DispatchFiles,
    dispatch_files,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_images import (
    required_image_types,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_passages import (
    acceptance_notes,
    receiver_passages,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.revalidation import (
    SourceRevalidation,
    candidate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import (
    reconcile_source_page,
    recover_source_history,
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
    NEXT_CHECKPOINT,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_native_reference import NativeReference
from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.hyper_targets import HyperAdoptionCandidate
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.domain.tool_permissions import RunExecutionLimit, narrower_permission
from zeekagent.domain.verification_policy import VerificationStrategy
from zeekagent.ports.api.coordination import (
    CoordinationInput,
    DelegatedInstruction,
    DelegationBinding,
    ReceiverPassage,
)
from zeekagent.ports.api.run_model_routes import (
    require_configuration_routes,
    require_receiver_capabilities,
)


def dispatch_id(item: str, revision: int) -> str:
    return f"dispatch:{item}:{revision}"


def stale() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The work item changed before admission.",
        409,
        retryable=True,
    )


_stopped = (
    select(runs)
    .select_from(
        assignments.join(runs, runs.c.id == assignments.c.run_id)
        .join(work_items, work_items.c.id == assignments.c.work_item_id)
        .join(objectives, objectives.c.id == work_items.c.objective_id)
    )
    .where(
        assignments.c.status == "active",
        assignments.c.generation == runs.c.generation,
        work_items.c.management_state == "managed",
        or_(objectives.c.intent == "stopped", work_items.c.intent == "stopped"),
        runs.c.status.not_in(("succeeded", "failed", "cancelled", "cancelling")),
    )
    .limit(16)
)


@dataclass(frozen=True)
class DispatchReservation:
    transition: str
    token: str
    source: CoordinationInput
    binding: DelegationBinding
    workspace_version: int
    intake_version: int
    activation_epoch: int
    item_version: int
    settings_revision: int
    item_epoch: int
    requirements_revision: int
    context_epoch: int
    outcome: str
    preferences: HyperExecutionPreferences
    verification_strategy: VerificationStrategy | None
    limit: RunExecutionLimit
    files: DispatchFiles
    image_types: tuple[str, ...]
    passages: tuple[ReceiverPassage, ...]
    adoption: HyperAdoptionCandidate | None
    session_destination: NativeReference | None = None
    result_for_synthesis: bool = False

    @property
    def routes(self) -> dict[str, str]:
        return self.files.routes

    def require_configuration(self, configuration: RunConfiguration) -> None:
        require_configuration_routes(configuration, self.routes)
        require_receiver_capabilities(
            configuration, tools=self.files.requires_tools, image_types=self.image_types
        )

    @property
    def instruction_text(self) -> str:
        text = self.outcome + acceptance_notes(self.passages) + self.files.instructions
        if self.result_for_synthesis:
            text += (
                "\nThe coordinator owns the overall decision. Before handing off, publish your "
                "verified business findings, figures and relevant filenames using "
                "report_to_coordinator with kind=result. Share only this assignment's "
                "decision-relevant observations."
            )
        return text


class DispatchJournal:
    def __init__(self, database: Database) -> None:
        self.database = database
        self.check_source_history = True

    async def reconcile_source_page(self, *, page_size: int = 32) -> bool:
        if page_size < 1:
            raise ValueError(
                "A source propagation page must have space for at least one recipient."
            )
        if self.check_source_history:
            self.check_source_history = await recover_source_history(self.database, page_size)
        return await reconcile_source_page(self.database, page_size) or self.check_source_history

    async def next_revalidation(self, shared_limit: int) -> SourceRevalidation | None:
        async with self.database.engine.connect() as connection:
            return await candidate(connection, shared_limit=shared_limit)

    async def settle_resumed_delivery(self) -> bool:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_delivery import (
            settle_resumed_delivery,
        )

        return await settle_resumed_delivery(self.database)

    async def scheduling_enabled(self) -> bool:
        if not self.database.may_have_managed_work:
            return False
        async with self.database.engine.connect() as connection:
            config, _ = await selection(connection)
            return config.can_dispatch

    async def pending_controls(self, *, check_checkpoint: bool) -> tuple[bool, str | None]:
        stopped = _stopped.with_only_columns(runs.c.id).exists()
        async with self.database.engine.connect() as connection:
            any_stopped, ticket = (
                await connection.execute(
                    select(stopped, NEXT_CHECKPOINT if check_checkpoint else null())
                )
            ).one()
        return bool(any_stopped), ticket

    async def stopped_runs(self, connection: AsyncConnection) -> list[RowMapping]:
        return list((await connection.execute(_stopped)).mappings())

    async def record_stop(self, tx: Transaction, limit: RunExecutionLimit, run_id: str) -> None:
        matching = (
            select(assignments.c.id)
            .where(
                assignments.c.work_item_id == limit.work_item_id,
                assignments.c.run_id == run_id,
                assignments.c.run_limit_ref == limit.id,
                assignments.c.status == "active",
            )
            .exists()
        )
        now = utc_now().isoformat()
        objective = await tx.connection.scalar(
            update(work_items)
            .where(
                work_items.c.id == limit.work_item_id,
                work_items.c.intent != "stopped",
                work_items.c.management_state == "managed",
                matching,
            )
            .values(
                intent="stopped",
                control_epoch=work_items.c.control_epoch + 1,
                version=work_items.c.version + 1,
                updated_at=now,
            )
            .returning(work_items.c.objective_id)
        )
        if objective:
            from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import (
                control_deliveries,
            )

            await control_deliveries(tx.connection, objective, "stop", now, item=limit.work_item_id)
            version = await tx.connection.scalar(
                update(objectives)
                .where(objectives.c.id == objective)
                .values(version=objectives.c.version + 1, updated_at=now)
                .returning(objectives.c.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": objective, "version": version},
                )
            )

    async def reserve(self, shared_limit: int) -> DispatchReservation | None:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import seats
        from zeekagent.adapters.storage.internal.persistence.startup_recovery import (
            workspace_reconciled,
        )

        progress = self.database.startup_recovery
        eligible = _eligible
        recovering = bool(progress and progress.remaining)
        if recovering:
            eligible = eligible.where(workspace_reconciled(work_items.c.workspace_id))

        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            config, _ = await selection(connection)
            if not config.can_dispatch:
                return None
            # A settled coordinator usually wakes to an empty ready queue. Probe its
            # covering index before aggregating reservations or historical assignments.
            if not await connection.scalar(has_ready_work):
                return None
            occupied, foreground = await seats(connection)
            if occupied >= config.max_active_work_items or occupied + foreground >= shared_limit:
                return None
            candidate = await next_dispatch(connection, recovering=recovering)
            if candidate is None:
                return None
        async with self.database.transaction() as tx:
            config, _ = await selection(tx.connection)
            if not config.can_dispatch:
                return None
            occupied, foreground = await seats(tx.connection)
            if occupied >= config.max_active_work_items or occupied + foreground >= shared_limit:
                return None
            row = (
                (
                    await tx.connection.execute(
                        eligible.where(
                            work_items.c.id == candidate,
                            ~_reserved,
                            target_resolutions.c.basis.is_distinct_from("native_run"),
                        )
                    )
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            return await self._reserve_item(tx, row)

    async def _reserve_item(self, tx: Transaction, row: RowMapping) -> DispatchReservation | None:
        now, token = utc_now().isoformat(), new_id("lease")
        receipt = dispatch_id(row["item"], row["input_revision"])
        epoch = await database_epoch(tx.connection)
        previous = await tx.connection.scalar(
            select(transitions.c.status).where(transitions.c.id == receipt)
        )
        if previous is None:
            await tx.connection.execute(
                insert(transitions).values(
                    id=receipt,
                    objective_id=row["objective"],
                    scope_kind="work_item",
                    scope_id=row["item"],
                    cause_ref=row["source_id"],
                    expected_version=row["version"],
                    input_revision=row["input_revision"],
                    database_epoch=epoch,
                    action="dispatch",
                    status="leased",
                    lease_token=token,
                    created_at=now,
                    updated_at=now,
                )
            )
        elif previous == "released":
            await tx.connection.execute(
                update(transitions)
                .where(transitions.c.id == receipt)
                .values(
                    status="leased",
                    lease_token=token,
                    expected_version=row["version"],
                    database_epoch=epoch,
                    reason=None,
                    version=transitions.c.version + 1,
                    updated_at=now,
                )
            )
        else:
            return None
        files = await dispatch_files(
            tx.connection, row["item"], row["workspace_id"], row["source_id"], row["mandate"]
        )
        if not files.routes or row["chosen_version"] != row["workspace_version"]:
            reason = (
                "source_dispatch_not_authorized"
                if not files.routes
                else "workspace_selection_changed"
            )
            await self.settle(tx, receipt, token, "blocked", reason)
            return None
        source = CoordinationInput(
            row["objective"],
            row["source_id"],
            row["source_revision"],
            row["text"],
            plan_revision=row["input_revision"],
        )
        if source.reference.content_digest != row["content_digest"]:
            await self.settle(tx, receipt, token, "blocked", "source_revision_changed")
            return None
        try:
            passages = await receiver_passages(tx.connection, row["item"], source)
            destination = (
                await session_destinations.for_dispatch(tx.connection, row["target_id"])
                if row["basis"] == "existing_session"
                else None
            )
            adoption = (
                await adoptions.for_dispatch(
                    tx.connection,
                    row["item"],
                    row["objective"],
                    row["input_revision"],
                    epoch,
                    row["workspace_id"],
                )
                if row["basis"] in ("native_task", "native_run")
                else None
            )
            images = await required_image_types(tx.connection, adoption.run_id) if adoption else ()
        except ServiceError as error:
            await self.settle(
                tx,
                receipt,
                token,
                "released" if error.retryable else "blocked",
                str(error.details.get("reason") or error.code.value),
            )
            return None
        binding = DelegationBinding(
            row["objective"],
            row["item"],
            row["workspace_id"],
            row["mandate"],
            row["mandate_version"],
            row["control_epoch"],
            epoch,
        )
        preferences = HyperExecutionPreferences.model_validate(row["execution_settings"])
        if row["input_revision"] > 1:
            from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
                objective_harness,
            )

            preferences.harness_mode = await objective_harness(
                tx.connection, row["objective"], epoch, row["input_revision"]
            )
        ceiling = row["permission_ceiling"]
        if destination and destination.new_session_task:
            ceiling = narrower_permission(ceiling, destination.new_session_task.permission_ceiling)
        limit = RunExecutionLimit(
            id=new_id("run_limit"),
            work_item_id=row["item"],
            mandate_id=row["mandate"],
            mandate_revision=row["mandate_version"],
            permission_level=narrower_permission(preferences.permission_level or ceiling, ceiling),
            authorized_permission=ceiling,
            source_passages_verified=True,
            development_history_only=destination is not None,
            allowed_model_routes=files.routes,
        )
        await tx.append_event(
            EventDraft(
                type="hyper.dispatch.changed",
                payload={
                    "objective_id": row["objective"],
                    "task_id": row["item"],
                    "state": "leased",
                },
            )
        )
        reporting = await goal_reporting(tx.connection, row["objective"])
        return DispatchReservation(
            transition=receipt,
            token=token,
            source=source,
            binding=binding,
            workspace_version=row["workspace_version"],
            intake_version=row["intake_version"],
            activation_epoch=row["activation_epoch"],
            item_version=row["version"],
            settings_revision=row["settings_revision"],
            item_epoch=row["item_epoch"],
            requirements_revision=row["requirements_revision"],
            context_epoch=row["context_epoch"],
            outcome=row["outcome"],
            preferences=preferences,
            verification_strategy=None
            if row["verification_strategy"] == "inherit"
            else row["verification_strategy"],
            limit=limit,
            files=files,
            image_types=images,
            passages=passages,
            adoption=adoption,
            session_destination=destination,
            result_for_synthesis=bool(reporting and reporting.synthesis),
        )

    @staticmethod
    async def _live_item(conn: AsyncConnection, run: Run) -> RowMapping | None:
        if not run.pending_hyper_adoption or run.execution_limit_ref or run.status != "running":
            return None
        if run.pending_approval_ids or run.pending_input_ids or not run.development_id:
            return None
        config, _ = await selection(conn)
        if not config.can_dispatch:
            return None
        current = (
            (
                await conn.execute(
                    _eligible.where(
                        work_items.c.id == run.pending_hyper_adoption,
                        target_resolutions.c.basis == "native_run",
                        ~_reserved,
                        select(transitions.c.id)
                        .where(
                            transitions.c.id == adoptions.PREFIX + work_items.c.id,
                            transitions.c.scope_id == run.id,
                            transitions.c.action == adoptions.ADOPT,
                            transitions.c.status == "pending",
                        )
                        .exists(),
                        ~select(run_continuations.c.run_id)
                        .where(
                            run_continuations.c.run_id == run.id,
                            run_continuations.c.status.in_(("queued", "claimed")),
                        )
                        .exists(),
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if current is None:
            return None
        from zeekagent.adapters.storage.internal.persistence.development_repository import (
            require_settled,
        )
        from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import seats

        try:
            await require_settled(conn, run.development_id, include_pending_children=True)
        except ServiceError:
            return None
        managed, _ = await seats(conn)
        # This native worker already holds a shared slot. Only the managed window grows.
        return current if managed < config.max_active_work_items else None

    @classmethod
    async def live_ready(cls, conn: AsyncConnection, run: Run) -> bool:
        return await cls._live_item(conn, run) is not None

    async def reserve_live(self, tx: Transaction, run: Run) -> DispatchReservation | None:
        row = await self._live_item(tx.connection, run)
        if row is None:
            return None
        return await self._reserve_item(tx, row)

    async def validate(self, tx: Transaction, reserved: DispatchReservation) -> None:
        b = reserved.binding
        config, _ = await selection(tx.connection)
        if (
            not config.can_dispatch
            or config.activation_epoch != reserved.activation_epoch
            or await database_epoch(tx.connection) != b.database_epoch
        ):
            raise stale()
        current = (
            (
                await tx.connection.execute(
                    _eligible.where(
                        work_items.c.id == b.work_item_id,
                        work_items.c.version == reserved.item_version,
                        work_items.c.control_epoch == reserved.item_epoch,
                        work_items.c.settings_revision == reserved.settings_revision,
                        work_items.c.input_revision == reserved.source.plan,
                        objectives.c.control_epoch == b.control_epoch,
                        or_(
                            objectives.c.review_required,
                            objectives.c.requirements_revision == reserved.requirements_revision,
                        ),
                        objectives.c.context_epoch == reserved.context_epoch,
                        workspace_binding_revision() == reserved.workspace_version,
                        mandates.c.version == b.mandate_revision,
                        select(transitions.c.id)
                        .where(
                            transitions.c.id == reserved.transition,
                            transitions.c.status == "leased",
                            transitions.c.lease_token == reserved.token,
                        )
                        .exists(),
                    )
                )
            )
            .mappings()
            .first()
        )
        if (
            current is None
            or current["intake_version"] != reserved.intake_version
            or current["text"] != reserved.source.text
            or current["content_digest"] != reserved.source.reference.content_digest
            or await receiver_passages(tx.connection, b.work_item_id, reserved.source)
            != reserved.passages
            or await dispatch_files(
                tx.connection,
                b.work_item_id,
                b.workspace_id,
                reserved.source.input_id,
                current["mandate"],
            )
            != reserved.files
        ):
            raise stale()

        if reserved.session_destination:
            if (
                await session_destinations.for_dispatch(tx.connection, current["target_id"])
                != reserved.session_destination
            ):
                raise session_destinations.changed()
        elif reserved.adoption:
            await adoptions.for_dispatch(
                tx.connection,
                b.work_item_id,
                b.objective_id,
                reserved.source.plan,
                b.database_epoch,
                b.workspace_id,
            )

    async def settle(
        self, tx: Transaction, receipt: str, token: str, state: str, reason: str | None = None
    ) -> None:
        now = utc_now().isoformat()
        row = (
            await tx.connection.execute(
                update(transitions)
                .where(
                    transitions.c.id == receipt,
                    transitions.c.status == "leased",
                    transitions.c.lease_token == token,
                )
                .values(
                    status=state,
                    reason=reason,
                    lease_token=None,
                    updated_at=now,
                    version=transitions.c.version + 1,
                )
                .returning(
                    transitions.c.objective_id,
                    transitions.c.scope_id,
                    transitions.c.expected_version,
                )
            )
        ).first()
        if row is None:
            return
        if state == "blocked":
            blocked_item = await tx.connection.scalar(
                update(work_items)
                .where(
                    work_items.c.id == row.scope_id,
                    work_items.c.version == row.expected_version,
                    work_items.c.session_id.is_(None),
                )
                .values(
                    dispatch_state="dispatch_blocked",
                    ready_since=None,
                    updated_at=now,
                    version=work_items.c.version + 1,
                )
                .returning(work_items.c.id)
            )
            if blocked_item is None:
                # A late failure belongs to the old preparation. A changed ready item
                # needs this dispatch key again, including after a service restart.
                state = "released"
                await tx.connection.execute(
                    update(transitions)
                    .where(transitions.c.id == receipt)
                    .values(status=state, reason="work_item_changed")
                )
        tx.may_unblock_runs = True
        if state == "released":
            await tx.append_event(
                EventDraft(
                    type="hyper.dispatch.changed",
                    payload={
                        "objective_id": row.objective_id,
                        "task_id": row.scope_id,
                        "state": state,
                    },
                )
            )
        if state in {"blocked", "accepted"}:
            version = await tx.connection.scalar(
                update(objectives)
                .where(objectives.c.id == row.objective_id)
                .values(version=objectives.c.version + 1, updated_at=now)
                .returning(objectives.c.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": row.objective_id, "version": version},
                )
            )

    async def bind(
        self,
        tx: Transaction,
        reserved: DispatchReservation,
        instruction: DelegatedInstruction,
        session: str,
        run_id: str,
    ) -> str:
        b, now = reserved.binding, utc_now().isoformat()
        run = (
            await tx.connection.execute(
                select(
                    runs.c.generation,
                    runs.c.snapshot_json["development_id"].as_string().label("development"),
                    runs.c.snapshot_json["config_digest"].as_string().label("digest"),
                ).where(runs.c.id == run_id, runs.c.session_id == session)
            )
        ).one()
        if reserved.session_destination and session != reserved.session_destination.session_id:
            raise session_destinations.changed()
        if reserved.adoption:
            selected = reserved.adoption
            if (session, run.development) != (selected.session_id, selected.development_id):
                raise adoptions.changed()
            await tx.connection.execute(
                update(transitions)
                .where(transitions.c.id == adoptions.PREFIX + b.work_item_id)
                .values(status="accepted", updated_at=now, version=transitions.c.version + 1)
            )
        instruction_id = new_id("hinput")
        await tx.connection.execute(
            insert(inputs).values(
                id=instruction_id,
                objective_id=b.objective_id,
                work_item_id=b.work_item_id,
                parent_input_id=reserved.source.input_id,
                client_request_id=instruction.logical_key,
                request_epoch=b.database_epoch,
                accepted_version=reserved.item_version + 1,
                input_revision=reserved.source.revision,
                issuer_kind="coordinator",
                issuer_ref="hyperagent",
                text=instruction.text,
                content_digest=instruction.payload_digest,
                mandate_revision=b.mandate_revision,
                control_epoch=b.control_epoch,
                delivery_state="delivered",
                created_at=now,
            )
        )
        await tx.connection.execute(
            insert(assignments).values(
                id=new_id("assignment"),
                work_item_id=b.work_item_id,
                run_id=run_id,
                generation=run.generation,
                input_revision=reserved.source.plan,
                settings_revision=reserved.settings_revision,
                config_digest=run.digest,
                run_limit_ref=reserved.limit.id,
                mandate_revision=b.mandate_revision,
                control_epoch=b.control_epoch,
                status="active",
                dispatch_key=instruction.logical_key,
                created_at=now,
                updated_at=now,
            )
        )
        await tx.connection.execute(
            update(work_items)
            .where(work_items.c.id == b.work_item_id)
            .values(
                session_id=session,
                development_id=run.development,
                dispatch_state="dispatched",
                ready_since=None,
                updated_at=now,
                version=work_items.c.version + 1,
            )
        )
        await self.settle(tx, reserved.transition, reserved.token, "accepted")
        await sync_copy_blocker(tx, session, failed_only=True)
        return instruction_id

    async def recover(self) -> None:
        leased = and_(transitions.c.action == "dispatch", transitions.c.status == "leased")
        async with self.database.engine.connect() as connection:
            config, _ = await selection(connection)
            # Only enable the fast path from the startup snapshot, before serving requests.
            self.database.may_have_managed_work = config.can_dispatch or bool(
                await connection.scalar(
                    select(
                        select(assignments.c.id)
                        .where(assignments.c.status.in_(("active", "review_required")))
                        .exists()
                    )
                )
            )
            if not await connection.scalar(select(select(transitions.c.id).where(leased).exists())):
                return
        async with self.database.transaction() as tx:
            await tx.connection.execute(
                update(transitions)
                .where(leased)
                .values(
                    status="released",
                    lease_token=None,
                    version=transitions.c.version + 1,
                    updated_at=utc_now().isoformat(),
                )
            )
            tx.may_unblock_runs = True
