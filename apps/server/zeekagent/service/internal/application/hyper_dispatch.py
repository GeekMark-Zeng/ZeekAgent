"""Prepare a selected workspace outside the writer and publish its native first turn once."""

import asyncio
import logging
from contextlib import AsyncExitStack
from functools import partial

from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import RunContinuationService
from zeekagent.adapters.engines.langgraph.agent.api.runs import (
    GRAPH_VERSION,
    RunAdmission,
    prepare_receiver,
)
from zeekagent.adapters.engines.runtime.execution.api.run_preparation import preparation_inputs
from zeekagent.adapters.storage.api.hyperagent import (
    DispatchJournal,
    DispatchReservation,
    NativeTaskAdmission,
    SettingsRestart,
    SourceRevalidation,
    TaskCheckpointJournal,
    accept_settings_restart,
    hold_revalidation,
    hold_settings_restart,
    managed_claim_gate,
    next_settings_restart,
)
from zeekagent.adapters.storage.api.hyperagent_inputs import (
    hold_input,
    resolve_input,
    terminal_ticket,
)
from zeekagent.adapters.storage.api.resource_records import session_record
from zeekagent.adapters.storage.api.resource_scope import require_session
from zeekagent.coordination.api.instructions import delegate_instruction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import InputTextBlock, Session, UserInput
from zeekagent.domain.runs import RunAccepted, RunConfiguration, TurnCreate
from zeekagent.domain.session_starts import SessionFromMessage
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.ports.api.run_model_routes import (
    issued_configuration_routes,
    require_receiver_capabilities,
)
from zeekagent.service.internal.application.session_starts import (
    PreparedSessionTurn,
    SessionStartService,
)
from zeekagent.service.internal.application.settings import SettingsService

logger = logging.getLogger(__name__)


class WorkspaceDispatch:
    def __init__(
        self,
        starts: SessionStartService,
        settings: SettingsService,
        capacity: int,
        continuations: RunContinuationService,
    ) -> None:
        self.starts, self.settings, self.capacity = starts, settings, capacity
        self.journal = DispatchJournal(starts.database)
        self.checkpoints = TaskCheckpointJournal(starts.database)
        self.continuations = continuations
        self.checking: asyncio.Task[None] | None = None
        self.checkpoint_retry_at = 0.0
        self.starts.runs.claim_gate = managed_claim_gate(starts.database, capacity)
        self.starts.runs.on_managed_stop = self.journal.record_stop
        self.admission = NativeTaskAdmission(
            self.journal, starts.runs.history, delegate_instruction
        )
        self.starts.runs.adopt_at_boundary = self.admission.adopt_running
        self.preparing: asyncio.Task[None] | None = None
        self.started = asyncio.Event()
        self.next_revalidation = 0.0
        self.next_settings_retry = 0.0
        self.next_input_retry = 0.0

    async def process_controls(self) -> None:
        if not self.starts.database.may_have_managed_work:
            return
        check = (self.checking is None or self.checking.done()) and (
            asyncio.get_running_loop().time() >= self.checkpoint_retry_at
        )
        stopped, ticket = await self.journal.pending_controls(check_checkpoint=check)
        if stopped:
            async with self.starts.database.transaction() as tx:
                for row in await self.journal.stopped_runs(tx.connection):
                    await self.starts.runs.request_cancel(tx, row, "The managed task was stopped.")
                tx.may_unblock_runs = True
        if ticket:
            self.checking = asyncio.create_task(self._check_checkpoint(ticket))
            self.checking.add_done_callback(self._finished)

    async def _check_checkpoint(self, ticket: str) -> None:
        db = self.starts.database
        async with db.maintenance.use():
            try:
                async with db.engine.connect() as conn:
                    current = await self.checkpoints.resolve(conn, ticket)
                await self.continuations.resume(
                    current.run,
                    current.request,
                    current.request.expected_version,
                    ticket,
                    guard=partial(
                        self.checkpoints.accept,
                        ticket=ticket,
                        activation_epoch=current.activation_epoch,
                    ),
                )
            except ServiceError as error:
                if error.retryable:
                    self.checkpoint_retry_at = asyncio.get_running_loop().time() + 1
                    return
                await self.checkpoints.hold(
                    ticket, str(error.details.get("reason") or error.code.value)
                )
            except (OSError, ValueError):
                await self.checkpoints.hold(ticket, "checkpoint_unavailable")

    async def try_prepare(self, admission: AsyncExitStack) -> bool:
        if self.preparing is not None and not self.preparing.done():
            return False
        propagated = await self.journal.reconcile_source_page()
        settled = await self.journal.settle_resumed_delivery()
        restart = (
            await next_settings_restart(self.starts.database)
            if asyncio.get_running_loop().time() >= self.next_settings_retry
            else None
        )
        if restart:
            work = self._restart(restart, admission.pop_all())
        elif reserved := await self.journal.reserve(self.capacity):
            work = self._prepare(reserved, admission.pop_all())
        elif asyncio.get_running_loop().time() >= self.next_input_retry and (
            followup := await terminal_ticket(self.starts.database)
        ):
            work = self._continue_input(followup, admission.pop_all())
        else:
            if asyncio.get_running_loop().time() < self.next_revalidation:
                return propagated or settled
            ticket = await self.journal.next_revalidation(self.capacity)
            if ticket is None:
                return propagated or settled
            work = self._revalidate(ticket, admission.pop_all())
        self.started.clear()
        self.preparing = asyncio.create_task(work)
        self.preparing.add_done_callback(self._finished)
        return True

    async def _continue_input(self, ticket: str, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            db, runs = self.starts.database, self.starts.runs
            try:
                async with db.engine.connect() as connection:
                    delivery = await resolve_input(connection, ticket)
                request = TurnCreate(
                    input=delivery.user_input(),
                    development_action="continue",
                    development_id=delivery.development,
                    busy_action="reject",
                )
                await runs.create_turn(
                    delivery.session,
                    request,
                    ticket,
                    admission=RunAdmission(
                        path=f"/hyperagent/work-items/{delivery.item}/inputs",
                        semantics={"command": ticket},
                        prepare=runs.prepare_configuration,
                        workflow_version_id=None,
                        graph_version=GRAPH_VERSION,
                        directed_input=delivery,
                    ),
                )
            except ServiceError as error:
                if error.retryable or error.code.value == "session_busy":
                    self.next_input_retry = asyncio.get_running_loop().time() + 1
                else:
                    async with db.transaction() as tx:
                        await hold_input(
                            tx, ticket, str(error.details.get("reason") or error.code.value)
                        )
            except Exception:
                async with db.transaction() as tx:
                    await hold_input(tx, ticket, "dispatch_preparation_failed")
                raise

    async def _restart(self, ticket: SettingsRestart, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            runs = self.starts.runs
            try:
                delivery = None
                if ticket.delivery_ticket:
                    async with runs.database.engine.connect() as connection:
                        delivery = await resolve_input(connection, ticket.delivery_ticket)
                instruction = (
                    delivery.user_input()
                    if delivery
                    else UserInput(
                        content_blocks=[
                            InputTextBlock(
                                type="text",
                                text="Continue this task with the updated model "
                                "from its saved results and outstanding work.",
                            )
                        ]
                    )
                )
                request = TurnCreate(
                    input=instruction,
                    development_action="continue",
                    development_id=ticket.development,
                    busy_action="reject",
                )
                await runs.create_turn(
                    ticket.session,
                    request,
                    ticket.ticket,
                    admission=RunAdmission(
                        path=f"/hyperagent/work-items/{ticket.decision}/replace-run",
                        semantics={"decision": ticket.decision},
                        prepare=runs.prepare_configuration,
                        workflow_version_id=None,
                        graph_version=GRAPH_VERSION,
                        settings_decision=ticket.decision,
                        directed_input=delivery,
                        guard=partial(accept_settings_restart, restart=ticket),
                    ),
                )
            except ServiceError as error:
                if error.retryable:
                    self.next_settings_retry = asyncio.get_running_loop().time() + 1
                else:
                    await hold_settings_restart(
                        runs.database, ticket, str(error.details.get("reason") or error.code.value)
                    )
            except Exception:
                await hold_settings_restart(runs.database, ticket, "replacement_preparation_failed")
                raise

    def _finished(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception() is not None:
            if task is self.checking:
                self.checkpoint_retry_at = asyncio.get_running_loop().time() + 1
            logger.error(
                "Workspace dispatch requires reconciliation (%s).", type(task.exception()).__name__
            )
        self.starts.database.run_queue_changed.set()

    async def _revalidate(self, ticket: SourceRevalidation, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            try:
                if ticket.blocked_reason:
                    await hold_revalidation(self.starts.database, ticket, ticket.blocked_reason)
                    return
                runs = self.starts.runs
                prior = await runs.configuration(ticket.previous_run)
                request = TurnCreate.model_validate(
                    {
                        "input": {
                            "content_blocks": [
                                {"type": "text", "text": p.local_text or p.text}
                                for p in ticket.passages
                            ]
                            or [{"type": "text", "text": ticket.instruction}]
                        },
                        "busy_action": "reject",
                        "development_action": "continue",
                        "development_id": ticket.development,
                        **({"model_ref": prior.model_ref} if ticket.settings_revision == 1 else {}),
                    }
                )

                async def prepare(session: Session, turn: TurnCreate) -> RunConfiguration:
                    configuration = await prepare_receiver(
                        self.starts.resolver.prepare,
                        session,
                        turn,
                        ticket.preferences,
                        ticket.routes,
                    )
                    require_receiver_capabilities(
                        configuration, tools=ticket.requires_tools, image_types=ticket.image_types
                    )
                    return configuration

                await runs.create_turn(
                    ticket.session,
                    request,
                    ticket.transition,
                    admission=RunAdmission(
                        path=f"/hyperagent/work-items/{ticket.item}/source-changes",
                        semantics={"source": ticket.transition},
                        prepare=prepare,
                        workflow_version_id=None,
                        graph_version=GRAPH_VERSION,
                        retry_of_run_id=ticket.previous_run,
                        source_revalidation=ticket,
                    ),
                )
            except ServiceError as error:
                if error.retryable:
                    self.next_revalidation = asyncio.get_running_loop().time() + 1
                else:
                    await hold_revalidation(
                        self.starts.database,
                        ticket,
                        str(error.details.get("reason") or error.code.value),
                    )
            except Exception:
                await hold_revalidation(self.starts.database, ticket, "dispatch_preparation_failed")
                raise

    async def _receiver(self, reserved: DispatchReservation) -> PreparedSessionTurn:
        user_input = UserInput(
            content_blocks=[
                InputTextBlock(type="text", text=p.local_text or p.text) for p in reserved.passages
            ]
            or [InputTextBlock(type="text", text=reserved.outcome)]
        )
        selected = reserved.adoption or reserved.session_destination
        if selected:
            routes = reserved.routes
            if reserved.adoption:
                original = await self.starts.runs.configuration(reserved.adoption.run_id)
                previous_routes = issued_configuration_routes(original)
                routes = {k: v for k, v in reserved.routes.items() if previous_routes.get(k) == v}
                turn = TurnCreate(
                    input=user_input,
                    busy_action="reject",
                    development_action="continue",
                    development_id=reserved.adoption.development_id,
                    model_ref=reserved.preferences.model_ref or original.model_ref,
                )
            else:
                turn = TurnCreate(
                    input=user_input,
                    busy_action="reject",
                    development_action="new",
                    harness_mode=reserved.preferences.harness_mode,
                    verification_strategy=reserved.verification_strategy,
                )
                if reserved.preferences.model_ref:
                    turn.model_ref = reserved.preferences.model_ref
            async with self.starts.database.engine.connect() as connection:
                await connection.exec_driver_sql("BEGIN")
                row = await require_session(connection, selected.session_id, writable=True)
                session = session_record(row)
                observed = await preparation_inputs(connection, row, turn)
            if self.starts.runs.prepare_workspace:
                await self.starts.runs.prepare_workspace(session)
            config = await prepare_receiver(
                self.starts.resolver.prepare, session, turn, reserved.preferences, routes
            )
            if not config.task_scope_required or not config.model_binding or not routes:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The selected native task needs review.",
                    409,
                    details={"reason": "adoption_source_changed"},
                )
            return PreparedSessionTurn(session, turn, config, None, observed)
        b = reserved.binding
        user, workspace = await self.settings.sources(b.workspace_id)
        effective = self.settings.record(b.workspace_id, user, workspace).effective
        request = SessionFromMessage.model_validate(
            {
                "workspace_id": b.workspace_id,
                "execution_mode": effective["execution_mode"],
                "model_ref": reserved.preferences.model_ref or effective.get("model_ref"),
                "reasoning_effort": reserved.preferences.reasoning_effort,
                "permission_level": reserved.limit.permission_level,
                "harness_mode": reserved.preferences.harness_mode,
                "verification_strategy": reserved.verification_strategy,
                "input": user_input,
            }
        )
        prepared = await self.starts.prepare_first(request)
        prepared.session.title = " ".join(reserved.outcome.split())[:80]
        return prepared

    async def _prepare(self, reserved: DispatchReservation, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            outcome, reason = "released", None
            try:
                prepared = await self._receiver(reserved)
                configuration = prepared.configuration
                reserved.require_configuration(configuration)
                async with self.starts.database.transaction() as tx:
                    await self.journal.validate(tx, reserved)
                    if reserved.adoption or reserved.session_destination:
                        session = prepared.session
                        limit = reserved.limit.model_copy()
                        limit.permission_level = narrower_permission(
                            limit.permission_level, session.permission_level
                        )
                        limit.authorized_permission = narrower_permission(
                            limit.authorized_permission or limit.permission_level,
                            session.permission_level,
                        )
                        limit.allowed_model_routes = issued_configuration_routes(configuration)
                        accepted = await self.starts.runs.admit_turn(
                            tx,
                            session.id,
                            prepared.turn,
                            prepared=configuration,
                            execution_limit=limit,
                            passages=reserved.passages,
                            prepared_inputs=prepared.preparation_inputs,
                        )
                        run = RunAccepted.model_validate(accepted.body)
                    else:
                        session, run = await self.starts.admit_first(
                            tx, prepared, reserved.limit, passages=reserved.passages
                        )
                    await self.admission.deliver(tx, reserved, session.id, run.run_id, run.turn_id)
                outcome = "accepted"
                self.starts.runs.prepare_accepted_model(configuration)
            except ServiceError as error:
                if error.retryable:
                    reason = "temporary_preparation_failure"
                else:
                    outcome, reason = (
                        "blocked",
                        str(error.details.get("reason") or error.code.value),
                    )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                outcome, reason = "blocked", "dispatch_preparation_failed"
                logger.error("Could not prepare a managed workspace (%s).", type(error).__name__)
            finally:
                if outcome != "accepted":
                    async with self.starts.database.transaction() as tx:
                        await self.journal.settle(
                            tx, reserved.transition, reserved.token, outcome, reason
                        )

    async def close(self) -> None:
        if self.checking is not None and not self.checking.done():
            self.checking.cancel()
            await asyncio.gather(self.checking, return_exceptions=True)
        if self.preparing is not None and not self.preparing.done():
            await self.started.wait()
            self.preparing.cancel()
            await asyncio.gather(self.preparing, return_exceptions=True)
