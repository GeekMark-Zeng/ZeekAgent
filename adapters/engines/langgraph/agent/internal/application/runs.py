"""Accept and claim persistent runs independently of HTTP client lifetimes."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from time import monotonic_ns
from typing import TYPE_CHECKING, Any, Literal

from pydantic import JsonValue
from sqlalchemy import insert, select, update
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.engines.runtime.execution.api.run_preparation import preparation_inputs
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api import run_tables as tables
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.hyperagent import (
    DispatchJournal,
    WorkItemSettings,
    replace_assignment,
    turn_settings,
)
from zeekagent.adapters.storage.api.pagination import Paginator
from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.api.resource_scope import require_session
from zeekagent.adapters.storage.api.run_history import RunHistoryQueries
from zeekagent.adapters.storage.api.run_queue import NEXT_RUN, ClaimClass, ClaimGate
from zeekagent.adapters.storage.api.run_repository import (
    RunInputBoundary,
    accepted,
    check_identity,
    pending_run_queues,
    read_control_states,
    read_input_boundary,
    read_run,
    run_event,
    run_record,
    run_row,
    save_run,
    transition,
)
from zeekagent.adapters.storage.api.startup_recovery import startup_claim_permission
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.developments import DevelopmentRouting
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.resources import ContentBlock, Session, Turn
from zeekagent.domain.runs import (
    TERMINAL_STATUSES,
    CheckpointRef,
    Run,
    RunCancel,
    RunConfiguration,
    RunStatus,
    TurnCreate,
)
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.domain.tool_permissions import RunExecutionLimit
from zeekagent.kernel.planning.managed_turns import prepare_receiver
from zeekagent.ports.api.coordination import ReceiverPassage
from zeekagent.ports.api.run_lifecycle import RunControlState
from zeekagent.ports.api.run_model_routes import (
    require_configuration_routes,
    require_receiver_capabilities,
)

if TYPE_CHECKING:
    from zeekagent.adapters.storage.api.hyperagent import SourceRevalidation
    from zeekagent.adapters.storage.api.hyperagent_inputs import DirectedInput

GRAPH_VERSION = "zeek-agent-v2"
RunPreparer = Callable[[Session, TurnCreate], Awaitable[RunConfiguration]]


@dataclass(frozen=True)
class RunAdmission:
    path: str
    semantics: dict[str, JsonValue]
    prepare: RunPreparer | None
    workflow_version_id: str | None
    graph_version: str
    existing_turn: Turn | None = None
    retry_of_run_id: str | None = None
    guard: Callable[[Transaction], Awaitable[None]] | None = None
    source_revalidation: "SourceRevalidation | None" = None
    settings_decision: str | None = None
    directed_input: "DirectedInput | None" = None


class RunService:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        *,
        clock_ns: Callable[[], int] = monotonic_ns,
        prepare_configuration: RunPreparer | None = None,
        prepare_workspace: Callable[[Session], Awaitable[None]] | None = None,
        prepare_model_import: Callable[[ModelBinding], None] | None = None,
    ) -> None:
        self.database = database
        self.settings = settings
        self.history = HistoryService(database)
        self.paginator = Paginator(database)
        self.clock_ns = clock_ns
        self.clock_epoch = new_id("clock")
        self.prepare_configuration = prepare_configuration
        self.prepare_workspace = prepare_workspace
        self.prepare_model_import = prepare_model_import
        self.on_success: Callable[[Transaction, Run], Awaitable[None]] | None = None
        self.development_router_model: Any = None
        self.claim_gate: ClaimGate | None = None
        self.adopt_at_boundary: (
            Callable[[Transaction, Run, RunConfiguration], Awaitable[Run]] | None
        ) = None
        self.on_managed_stop: (
            Callable[[Transaction, RunExecutionLimit, str], Awaitable[None]] | None
        ) = None

    async def input_boundary(self, run_id: str) -> RunInputBoundary:
        async with self.database.engine.connect() as connection:
            return await read_input_boundary(
                connection, run_id, include_adoption=self.adopt_at_boundary is not None
            )

    async def live_adoption_ready(self, run: Run) -> bool:
        if not self.adopt_at_boundary or not run.pending_hyper_adoption:
            return False
        async with self.database.engine.connect() as connection:
            return await DispatchJournal.live_ready(connection, run)

    async def apply_live_adoption(self, run: Run, configuration: RunConfiguration) -> Run:
        if not self.adopt_at_boundary or not run.pending_hyper_adoption or not run.development_id:
            return run
        from zeekagent.adapters.storage.api.task_scope_admission import scope_lock

        async with scope_lock(self.database, run.development_id), self.database.transaction() as tx:
            current = run_record(await run_row(tx.connection, run.id))
            check_identity(current, generation=run.generation)
            return await self.adopt_at_boundary(tx, current, configuration)

    def _elapsed_delta(self, row: RowMapping, now_ns: int) -> int:
        if (
            row["status"] != "running"
            or row["clock_epoch"] != self.clock_epoch
            or row["clock_last_ns"] is None
        ):
            return 0
        return max(0, now_ns - int(row["clock_last_ns"])) // 1_000_000

    async def _transition(
        self,
        transaction: Transaction,
        row: RowMapping,
        status: RunStatus,
        reason: str | None = None,
        *,
        worker_owner: str | None = None,
    ) -> Run:
        now_ns = self.clock_ns()
        current = run_record(row)
        if status in {"failed", "cancelled", "recovery_required"}:
            from zeekagent.adapters.storage.api.phase_timings import close_open_phases

            closed = await close_open_phases(transaction, current, reason, utc_now())
            if closed.version != current.version:
                row = await run_row(transaction.connection, current.id)
                current = closed
        if status in TERMINAL_STATUSES and current.awaiting_children:
            await save_run(transaction, current.model_copy(update={"awaiting_children": False}))
            row = await run_row(transaction.connection, current.id)
        updated = await transition(
            transaction,
            row,
            status,
            reason,
            worker_owner=worker_owner,
            elapsed_ms=run_record(row).elapsed_ms + self._elapsed_delta(row, now_ns),
            clock_epoch=self.clock_epoch if status == "running" else None,
            clock_last_ns=now_ns if status == "running" else None,
        )
        if status in TERMINAL_STATUSES:
            from zeekagent.adapters.engines.runtime.agent.api.development_completion import (
                settle_terminal_development,
            )

            await settle_terminal_development(transaction, updated, row["config_snapshot_id"])
        return updated

    async def account_active_time(self, run_id: str, generation: int) -> Run:
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, generation=generation)
            if run.status != "running":
                return run
            if row["clock_epoch"] != self.clock_epoch:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The run requires worker reconciliation before timing resumes.",
                    409,
                )
            delta = self._elapsed_delta(row, self.clock_ns())
            if not delta:
                return run
            updated = await save_run(
                transaction,
                run.model_copy(update={"elapsed_ms": run.elapsed_ms + delta}),
                clock_last_ns=int(row["clock_last_ns"]) + delta * 1_000_000,
            )
            await run_event(
                transaction,
                updated,
                "run.status",
                {
                    "status": updated.status,
                    "version": updated.version,
                    "reason": None,
                },
            )
            return updated

    async def get(self, run_id: str) -> Run:
        async with self.database.engine.connect() as connection:
            return await read_run(connection, run_id)

    async def control_states(self, identifiers: Sequence[str]) -> dict[str, RunControlState]:
        async with self.database.engine.connect() as connection:
            return await read_control_states(connection, identifiers)

    async def configuration(self, run_id: str) -> RunConfiguration:
        from zeekagent.adapters.storage.api.run_configuration import read_run_configuration

        return await read_run_configuration(self.database, run_id)

    async def needs_source_routing(self, run: Run) -> bool:
        from zeekagent.adapters.storage.api.run_access import needs_source_routing

        async with self.database.engine.connect() as connection:
            return await needs_source_routing(connection, run.session_id, run.id)

    async def completion_pending(self, run: Run) -> bool:
        from zeekagent.adapters.engines.langgraph.execution.api.user_decisions import (
            latest_completion,
        )

        return bool(await latest_completion(self.database, run, pending=True))

    async def await_children(self, run: Run) -> None:
        from .async_run_waits import (
            mark_waiting,
        )

        await mark_waiting(self, run)

    async def has_workflow_in_progress(self, run: Run) -> bool:
        from zeekagent.adapters.storage.api.workflow_activity import workflow_in_progress

        return await workflow_in_progress(self.database, run)

    async def confirm_checkpoint(
        self,
        run_id: str,
        generation: int,
        reference: CheckpointRef,
        superstep: int,
        *,
        expected_version: int | None = None,
    ) -> Run:
        async with self.database.transaction() as transaction:
            run = run_record(await run_row(transaction.connection, run_id))
            check_identity(run, generation=generation, version=expected_version)
            if (reference.thread_id, reference.graph_version, reference.config_digest) != (
                run.thread_id,
                run.graph_version,
                run.config_digest,
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The checkpoint does not match this execution configuration.",
                    409,
                )
            if run.checkpoint_ref == reference and run.checkpoint_sync == "confirmed":
                return run
            updated = await save_run(
                transaction,
                run.model_copy(
                    update={
                        "checkpoint_ref": reference,
                        "checkpoint_sync": "confirmed",
                    }
                ),
            )
            await run_event(
                transaction,
                updated,
                "checkpoint.confirmed",
                {
                    "checkpoint_ref": reference.model_dump(mode="json"),
                    "superstep": superstep,
                },
            )
            return updated

    async def create_turn(
        self,
        session_id: str,
        request: TurnCreate,
        key: str,
        *,
        admission: RunAdmission | None = None,
    ) -> MutationResult:
        prepared: RunConfiguration | None = None
        prepared_inputs: dict[str, Any] | None = None
        routing: DevelopmentRouting | None = None
        preparer = admission.prepare if admission else self.prepare_configuration
        managed: WorkItemSettings | None = None
        check_managed = (
            self.database.may_have_managed_work
            and request.development_action != "new"
            and not (admission and (admission.source_revalidation or admission.workflow_version_id))
        )

        async def prepare() -> None:
            nonlocal prepared, prepared_inputs, routing, managed
            async with self.database.engine.connect() as connection:
                row = await require_session(connection, session_id)
                prepared_inputs = await preparation_inputs(connection, row, request)
                session = session_record(row)
                if check_managed:
                    managed = await turn_settings(
                        connection,
                        session_id,
                        request.development_id,
                        unfinished=request.development_action == "auto",
                    )
            if self.prepare_workspace is not None:
                await self.prepare_workspace(session)
            if preparer is not None:
                prepared = (
                    await prepare_receiver(
                        preparer, session, request, managed.preferences, managed.routes
                    )
                    if managed
                    else await preparer(session, request)
                )
                if prepared.task_scope_required:
                    from zeekagent.adapters.engines.langgraph.agent.api.development_routing import (
                        route_development,
                    )

                    routing = await route_development(self, session, request, prepared)
                    if check_managed and routing and routing.relation == "continue" and not managed:
                        async with self.database.engine.connect() as connection:
                            managed = await turn_settings(
                                connection, session_id, routing.development_id
                            )
                        if managed:
                            prepared = await prepare_receiver(
                                preparer, session, request, managed.preferences, managed.routes
                            )

        async def create(transaction: Transaction) -> MutationResult:
            return await self.admit_turn(
                transaction,
                session_id,
                request,
                prepared=prepared,
                prepared_inputs=prepared_inputs,
                admission=admission,
                routing=routing,
                managed=managed,
            )

        accepted = await self.database.mutate(
            "POST",
            admission.path if admission else f"/api/v1/sessions/{session_id}/turns",
            key,
            admission.semantics
            if admission
            else request.model_dump(mode="json", exclude_unset=True),
            create,
            prepare=prepare if preparer is not None or self.prepare_workspace is not None else None,
        )
        self.prepare_accepted_model(prepared)
        return accepted

    def prepare_accepted_model(self, configuration: RunConfiguration | None) -> None:
        if self.prepare_model_import and configuration and configuration.model_binding:
            self.prepare_model_import(configuration.model_binding)

    async def admit_turn(
        self,
        transaction: Transaction,
        session_id: str,
        request: TurnCreate,
        *,
        prepared: RunConfiguration | None = None,
        prepared_inputs: dict[str, Any] | None = None,
        admission: RunAdmission | None = None,
        routing: DevelopmentRouting | None = None,
        execution_limit: RunExecutionLimit | None = None,
        managed: WorkItemSettings | None = None,
        passages: tuple[ReceiverPassage, ...] | None = None,
    ) -> MutationResult:
        """Persist one accepted turn inside the caller's business transaction."""
        if admission is not None and admission.guard is not None:
            await admission.guard(transaction)
        session = await require_session(transaction.connection, session_id, writable=True)
        if prepared_inputs is not None and prepared_inputs != await preparation_inputs(
            transaction.connection, session, request
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Session defaults changed while preparing the turn. Retry the request.",
                409,
                retryable=True,
            )
        model_ref = (
            request.model_ref if "model_ref" in request.model_fields_set else session["model_ref"]
        )
        configuration = prepared or RunConfiguration(
            model_ref=model_ref,
            execution_mode=session["execution_mode"],
            workspace_id=session["workspace_id"],
            context_epoch=session["context_epoch"],
            limits=self.settings.limits.model_dump(mode="json"),
        )
        recheck = admission.source_revalidation if admission else None
        directed = admission.directed_input if admission else None
        if directed:
            from zeekagent.adapters.storage.api.hyperagent_inputs import validate_turn

            if (
                session_id != directed.session
                or request.development_id != directed.development
                or request.development_action != "continue"
                or request.input != directed.user_input()
            ):
                raise ValueError(
                    "An addressed turn must retain its verified user input and development."
                )
            await validate_turn(transaction, directed)
            require_configuration_routes(configuration, directed.routes)
            passages = directed.passages
        if recheck is not None:
            from zeekagent.adapters.storage.api.hyperagent import begin_revalidation

            if (
                session_id != recheck.session
                or request.development_id != recheck.development
                or not admission
                or admission.retry_of_run_id != recheck.previous_run
                or admission.existing_turn is not None
            ):
                raise ValueError(
                    "Source revalidation requires a fresh turn in the original execution scope."
                )
            epoch = await begin_revalidation(transaction, recheck)
            configuration = configuration.model_copy(update={"context_epoch": epoch})
            if recheck.queued_retry:
                # The ticket was rechecked under this writer. No worker or effect owns this
                # retry. Retire its old turn without interpreting supersession as a user stop.
                queued_source = await run_row(transaction.connection, recheck.previous_run)
                reason = "The queued retry was replaced after its upstream input changed."
                await self._transition(transaction, queued_source, "cancelling", reason)
                queued_source = await run_row(transaction.connection, recheck.previous_run)
                await self._transition(transaction, queued_source, "cancelled", reason)
        if request.busy_action == "reject":
            queued = await transaction.connection.scalar(
                select(tables.runs.c.id)
                .where(tables.runs.c.session_id == session_id, tables.runs.c.status == "queued")
                .limit(1)
            )
            if session["active_run_id"] is not None or queued is not None:
                raise ServiceError(
                    ErrorCode.SESSION_BUSY,
                    "The session already has active or queued work.",
                    409,
                    details={
                        "active_run_id": session["active_run_id"],
                        "queued_run_id": queued,
                    },
                )
        run_id = new_id("run")
        harness_applied = False
        if configuration.task_scope_required:
            from zeekagent.adapters.storage.api.development_repository import admit_development

            development = await admit_development(
                transaction.connection,
                session_id=session_id,
                run_id=run_id,
                action="new" if configuration.workflow is not None else request.development_action,
                requested_id=request.development_id,
                routing=routing,
                harness=configuration.harness,
                verification_strategy=request.verification_strategy,
                verification_policy_target=request.verification_policy_target,
                text="\n".join(
                    block.text for block in request.input.content_blocks if block.type == "text"
                ),
            )
            configuration = configuration.model_copy(
                update={
                    "development_id": development.development_id,
                    "development_epoch": development.execution_epoch,
                }
            )
            from zeekagent.adapters.storage.api.development_repository import get_development

            target = await get_development(transaction.connection, development.development_id)
            # Routing can choose an existing development after configuration was prepared.
            # Keep its frozen policy (including the absence of a pre-upgrade policy).
            configuration = configuration.model_copy(update={"harness": target.harness})
            harness_applied = (
                development.relation == "new"
                and request.harness_mode is not None
                and target.harness is not None
                and target.harness.source == "draft"
            )
            if target.verification_policy is not None:
                configuration = configuration.model_copy(
                    update={
                        "verification_policy": target.verification_policy.model_dump(mode="json")
                    }
                )
        # Validate against the routed development, not a draft override on a follow-up.
        if configuration.required_delegations and configuration.harness:
            configuration.harness.require_delegation()
        previous = admission.retry_of_run_id if admission else None
        if (
            self.database.may_have_managed_work
            and execution_limit is None
            and recheck is None
            and configuration.development_id
            and configuration.workflow is None
        ):
            latest = await turn_settings(
                transaction.connection, session_id, configuration.development_id
            )
            if latest != managed:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The work-item settings changed during turn admission.",
                    409,
                    details={"reason": "managed_control_changed"},
                )
            if latest:
                require_configuration_routes(configuration, latest.routes)
                require_receiver_capabilities(
                    configuration, tools=latest.needs_tools, image_types=latest.image_types
                )
                previous = previous or latest.run
        if previous is not None:
            from zeekagent.adapters.storage.api.run_access import read_run_access

            _, inherited = await read_run_access(transaction.connection, session_id, previous)
            if inherited is not None:
                execution_limit = inherited.model_copy(update={"id": new_id("run_limit")})
                if recheck is not None:
                    execution_limit.allowed_model_routes = dict(recheck.routes)
                    execution_limit.source_passages_verified = True
        if execution_limit is not None:
            configuration = configuration.model_copy(update={"execution_limit": execution_limit})
        elif configuration.execution_limit is not None:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The Run permission record needs review.", 403
            )
        digest = content_digest(configuration.model_dump(mode="json"))
        if admission is not None and admission.existing_turn is not None:
            turn = admission.existing_turn
            await self.history.record_message(
                transaction,
                session_id,
                "coordinator" if execution_limit else "user",
                [
                    ContentBlock(
                        type="text",
                        text="Retry this task using the current workspace "
                        "and the preceding results. "
                        "Reassess completed work before repeating any effects.",
                    )
                ],
                turn_id=turn.id,
                agent_name="HyperAgent" if execution_limit else None,
                source_ids=[admission.retry_of_run_id] if admission.retry_of_run_id else [],
            )
        else:
            source = (
                recheck.source if recheck else admission.settings_decision if admission else None
            )
            turn = await self.history.record_turn(
                transaction,
                session_id,
                request.input,
                source_ids=[source] if source else None,
                passages=recheck.passages if recheck else passages,
                coordinator=bool(admission and admission.settings_decision),
            )
        now = utc_now()
        config_id = new_id("config")
        run = Run(
            harness_mode=configuration.harness.mode if configuration.harness else None,
            harness_mode_source=configuration.harness.source if configuration.harness else None,
            id=run_id,
            execution_limit=execution_limit,
            execution_limit_ref=execution_limit.id if execution_limit else None,
            created_at=now,
            updated_at=now,
            turn_id=turn.id,
            session_id=session_id,
            development_id=configuration.development_id,
            status="queued",
            thread_id=new_id("thread"),
            config_digest=digest,
            graph_version=admission.graph_version if admission else GRAPH_VERSION,
            workflow_version_id=admission.workflow_version_id if admission else None,
            retry_of_run_id=admission.retry_of_run_id if admission else None,
        )
        await transaction.connection.execute(
            insert(tables.config_snapshots).values(
                id=config_id,
                digest=digest,
                snapshot_json=configuration.model_dump(mode="json"),
                created_at=now.isoformat(),
            )
        )
        await transaction.connection.execute(
            insert(tables.graph_threads).values(
                thread_id=run.thread_id,
                session_id=session_id,
                graph_version=run.graph_version,
                config_digest=digest,
                status="queued",
            )
        )
        await transaction.connection.execute(
            insert(tables.runs).values(
                id=run.id,
                version=1,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                session_id=session_id,
                turn_id=turn.id,
                thread_id=run.thread_id,
                config_snapshot_id=config_id,
                generation=1,
                status="queued",
                snapshot_json=run.model_dump(mode="json"),
            )
        )
        if admission is not None and admission.existing_turn is not None:
            await transaction.update_versioned(
                history.turns,
                turn.id,
                turn.version,
                {"effective_run_id": run.id, "status": "queued", "updated_at": now.isoformat()},
            )
        else:
            await transaction.connection.execute(
                update(history.turns)
                .where(history.turns.c.id == turn.id)
                .values(effective_run_id=run.id)
            )
        if previous and run.execution_limit is not None:
            await replace_assignment(transaction, previous, run, fresh_inputs=recheck is not None)
        if directed:
            from zeekagent.adapters.storage.api.hyperagent_inputs import record_delivery

            if (
                previous != directed.previous_run
                or not run.execution_limit
                or run.execution_limit.work_item_id != directed.item
            ):
                raise ValueError("The addressed turn requires the current managed assignment.")
            await record_delivery(transaction, directed, run, self.history)
        if recheck is not None:
            from zeekagent.adapters.storage.api.hyperagent import record_revalidation_instruction

            receipt = await record_revalidation_instruction(transaction, recheck)
            await self.history.record_message(
                transaction,
                session_id,
                "coordinator",
                [ContentBlock(type="text", text=recheck.instruction)],
                agent_name="HyperAgent",
                turn_id=turn.id,
                source_ids=[recheck.source, receipt],
            )
        await run_event(transaction, run, "run.created", {"status": "queued", "version": 1})
        return accepted(run, harness_selection_applied=harness_applied)

    async def claim(
        self, worker_owner: str, excluded_run_ids: tuple[str, ...] = (), *, kind: ClaimClass = "any"
    ) -> Run | None:
        from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import (
            claim_continuation,
        )

        # Idle scans share a read connection. Only the transaction below can grant a lease.
        async with self.database.engine.connect() as connection:
            allowed = await startup_claim_permission(
                self.database, self.claim_gate, connection, kind
            )
            has_run, has_resume = await pending_run_queues(connection, excluded_run_ids, allowed)
        if has_resume:
            resumed = await claim_continuation(self, worker_owner, excluded_run_ids, kind=kind)
            if resumed is not None:
                return resumed
        if not has_run:
            return None
        async with self.database.transaction() as transaction:
            allowed = await startup_claim_permission(
                self.database, self.claim_gate, transaction.connection, kind
            )
            query = NEXT_RUN if allowed is None else NEXT_RUN.where(allowed)
            row = (
                (await transaction.connection.execute(query, {"excluded": excluded_run_ids}))
                .mappings()
                .first()
            )
            if row is None:
                return None
            await self.activate_development(transaction, row)
            return await self._transition(transaction, row, "running", worker_owner=worker_owner)

    async def activate_development(self, transaction: Transaction, row: RowMapping) -> None:
        from zeekagent.adapters.storage.api.development_repository import (
            activate_development_execution,
        )

        configuration = RunConfiguration.model_validate(
            await transaction.connection.scalar(
                select(tables.config_snapshots.c.snapshot_json).where(
                    tables.config_snapshots.c.id == row["config_snapshot_id"]
                )
            )
        )
        if configuration.task_scope_required:
            from zeekagent.adapters.storage.api.task_constraints import accept_scope_input
            from zeekagent.domain.task_constraints import ScopeInput

            run = run_record(row)
            await accept_scope_input(
                transaction.connection,
                run,
                ScopeInput(kind="turn", id=run.turn_id, run_id=run.id),
            )
        if configuration.development_epoch is not None:
            assert configuration.development_id is not None
            await activate_development_execution(
                transaction.connection,
                configuration.development_id,
                row["id"],
                configuration.development_epoch,
            )

    async def cancel(
        self, run_id: str, request: RunCancel, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree."
            )

        async def cancel(transaction: Transaction) -> MutationResult:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, generation=request.expected_generation)
            # Stopping is monotonic within one generation. Clock accounting and
            # progress updates must not invalidate an already requested stop.
            if version > run.version:
                check_identity(run, version=version)
            return accepted(await self.request_cancel(transaction, row, request.reason))

        return await self.database.mutate(
            "POST",
            f"/api/v1/runs/{run_id}/cancel",
            key,
            request.model_dump(mode="json"),
            cancel,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def request_cancel(
        self,
        transaction: Transaction,
        row: RowMapping,
        reason: str,
        *,
        settings_change: bool = False,
    ) -> Run:
        run = run_record(row)
        if run.status in TERMINAL_STATUSES:
            return run
        if (
            not settings_change
            and run.execution_limit is not None
            and self.on_managed_stop is not None
        ):
            await self.on_managed_stop(transaction, run.execution_limit, run.id)
        if run.status == "cancelling":
            return run
        return await self._transition(
            transaction, row, "cancelling", reason, worker_owner=row["worker_owner"]
        )

    async def finish(
        self,
        run_id: str,
        generation: int,
        status: Literal["succeeded", "failed", "cancelled", "recovery_required"],
        reason: str | None = None,
    ) -> Run:
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, generation=generation)
            if run.status in TERMINAL_STATUSES:
                return run
            if (
                status == "succeeded"
                and self.adopt_at_boundary
                and run.pending_hyper_adoption
                and await DispatchJournal.live_ready(transaction.connection, run)
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "A selected mandate is ready for this Run.",
                    409,
                    details={"reason": "live_adoption_pending"},
                )
            if status == "succeeded" and run.execution_limit is not None:
                from zeekagent.adapters.storage.api.hyperagent_inputs import pending_input_scope

                if await pending_input_scope(transaction.connection, run_id):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The work item has a new addressed input.",
                        409,
                        details={"reason": "addressed_input_pending"},
                    )
            if status == "succeeded" and (run.pending_input_ids or run.pending_approval_ids):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Pending input and approvals must be processed before completing the run.",
                    409,
                )
            finished = await self._transition(transaction, row, status, reason)
            if status == "succeeded" and self.on_success is not None:
                await self.on_success(transaction, finished)
            return finished

    async def set_waiting(
        self,
        run_id: str,
        generation: int,
        status: Literal["paused", "waiting_input", "waiting_approval"],
        reason: str,
    ) -> Run:
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, run_id)
            check_identity(run_record(row), generation=generation)
            return await self._transition(transaction, row, status, reason)

    async def recover_interrupted(self) -> list[Run]:
        recovered = []
        async with self.database.transaction() as transaction:
            rows = (
                (
                    await transaction.connection.execute(
                        select(tables.runs).where(
                            tables.runs.c.status.in_(["running", "cancelling"])
                        )
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                if row["status"] == "cancelling" and row["slot_session_id"] is None:
                    recovered.append(await self._transition(transaction, row, "cancelled"))
                else:
                    recovered.append(await self._interrupt(transaction, row))
        return recovered

    async def recover_worker(self, run_id: str, generation: int, owner: str) -> None:
        """Quarantine a departed worker only while its exact claim is still current."""
        from zeekagent.adapters.storage.api.interrupted_executions import InterruptedExecutions

        async with self.database.transaction() as tx:
            row = await run_row(tx.connection, run_id)
            if (
                row["generation"] != generation
                or row["worker_owner"] != owner
                or row["status"] not in {"running", "cancelling"}
            ):
                return
            await InterruptedExecutions(self.database).seal(tx, run_id)
            # Finishing a model attempt can update usage and the version of this same run.
            await self._interrupt(tx, await run_row(tx.connection, run_id))

    async def _interrupt(self, transaction: Transaction, row: RowMapping) -> Run:
        run = await self._transition(
            transaction,
            row,
            "recovery_required",
            "The previous worker stopped before reconciliation.",
        )
        await run_event(
            transaction,
            run,
            "recovery.required",
            {
                "operation_ids": [],
                "reason": "Worker ownership was interrupted.",
                "available_actions": ["reconcile", "abort"],
            },
        )
        return run

    async def list_session_runs(
        self,
        session_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        return await RunHistoryQueries(self.database).session_page(
            session_id, limit=limit, cursor=cursor, snapshot_cursor=snapshot_cursor
        )

    async def list_turn_runs(
        self,
        turn_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            if (
                await transaction.connection.scalar(
                    select(history.turns.c.id).where(history.turns.c.id == turn_id)
                )
                is None
            ):
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Turn not found.", 404)
            values = (
                (
                    await transaction.connection.execute(
                        select(tables.runs.c.snapshot_json)
                        .where(tables.runs.c.turn_id == turn_id)
                        .order_by(tables.runs.c.created_at, tables.runs.c.id)
                    )
                )
                .scalars()
                .all()
            )
            return [Run.model_validate(value).model_dump(mode="json") for value in values]

        return await self.paginator.page(
            {"resource": "turn_runs", "turn_id": turn_id},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
