"""Prepare a selected workspace outside the writer and publish its native first turn once."""

import asyncio
import logging
from contextlib import AsyncExitStack
from functools import partial

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock, Session
from zeekagent.domain.runs import RunConfiguration, TurnCreate
from zeekagent.domain.session_starts import SessionFromMessage
from zeekagent.modules.agent.api.run_continuations import RunContinuationService
from zeekagent.modules.agent.api.runs import GRAPH_VERSION, RunAdmission, prepare_receiver
from zeekagent.modules.contracts.api.run_model_routes import require_configuration_routes
from zeekagent.modules.hyperagent.api.instructions import delegate_instruction
from zeekagent.modules.service.internal.application.session_starts import SessionStartService
from zeekagent.modules.service.internal.application.settings import SettingsService
from zeekagent.modules.storage.api.hyperagent import (
    DispatchJournal,
    DispatchReservation,
    SettingsRestart,
    SourceRevalidation,
    TaskCheckpointJournal,
    accept_settings_restart,
    hold_revalidation,
    hold_settings_restart,
    managed_claim_gate,
    next_settings_restart,
)
from zeekagent.modules.storage.api.hyperagent_inputs import (
    hold_input,
    resolve_input,
    terminal_ticket,
)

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
                    guard=partial(self.checkpoints.accept, ticket=ticket),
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
            request = TurnCreate.model_validate(
                {
                    "input": {
                        "content_blocks": [
                            {
                                "type": "text",
                                "text": "Continue this task with the updated model "
                                "from its saved results and outstanding work.",
                            }
                        ]
                    },
                    "development_action": "continue",
                    "development_id": ticket.development,
                    "busy_action": "reject",
                }
            )
            try:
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
                                {"type": "text", "text": p.text} for p in ticket.passages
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
                    return await prepare_receiver(
                        self.starts.resolver.prepare,
                        session,
                        turn,
                        ticket.preferences,
                        ticket.routes,
                    )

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

    async def _prepare(self, reserved: DispatchReservation, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            outcome, reason = "released", None
            try:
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
                        "input": {
                            "content_blocks": [
                                {"type": "text", "text": p.text} for p in reserved.passages
                            ]
                            or [{"type": "text", "text": reserved.outcome}]
                        },
                    }
                )
                prepared = await self.starts.prepare_first(request)
                configuration = prepared.configuration
                require_configuration_routes(configuration, reserved.routes)
                prepared.session.title = " ".join(reserved.outcome.split())[:80]
                instruction = delegate_instruction(reserved.source, b, reserved.instruction_text)
                async with self.starts.database.transaction() as tx:
                    await self.journal.validate(tx, reserved)
                    session, run = await self.starts.admit_first(
                        tx, prepared, reserved.limit, passages=reserved.passages
                    )
                    receipt = await self.journal.bind(
                        tx, reserved, instruction, session.id, run.run_id
                    )
                    await self.starts.runs.history.record_message(
                        tx,
                        session.id,
                        "coordinator",
                        [ContentBlock(type="text", text=instruction.text)],
                        agent_name="HyperAgent",
                        turn_id=run.turn_id,
                        source_ids=[reserved.source.input_id, receipt],
                    )
                outcome = "accepted"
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
