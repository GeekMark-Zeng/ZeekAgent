"""Prepare a selected workspace outside the writer and publish its native first turn once."""

import asyncio
import logging
from contextlib import AsyncExitStack

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import ContentBlock, Session
from zeekagent.domain.runs import RunConfiguration, TurnCreate
from zeekagent.domain.session_starts import SessionFromMessage
from zeekagent.modules.agent.api.runs import GRAPH_VERSION, RunAdmission
from zeekagent.modules.contracts.api.run_model_routes import require_routes
from zeekagent.modules.hyperagent.api.instructions import delegate_instruction
from zeekagent.modules.service.internal.application.session_starts import SessionStartService
from zeekagent.modules.service.internal.application.settings import SettingsService
from zeekagent.modules.storage.api.hyperagent import (
    DispatchJournal,
    DispatchReservation,
    SourceRevalidation,
    hold_revalidation,
    managed_claim_gate,
)

logger = logging.getLogger(__name__)


def require_configuration_routes(configuration: RunConfiguration, routes: dict[str, str]) -> None:
    for model in (
        configuration.model_binding,
        *configuration.fallback_bindings,
        configuration.intent_binding,
        *configuration.intent_fallback_bindings,
        configuration.summary_binding,
        *configuration.summary_fallback_bindings,
        configuration.extraction_binding,
        *configuration.extraction_fallback_bindings,
    ):
        if model is not None:
            require_routes(model, routes)


class WorkspaceDispatch:
    def __init__(
        self, starts: SessionStartService, settings: SettingsService, capacity: int
    ) -> None:
        self.starts, self.settings, self.capacity = starts, settings, capacity
        self.journal = DispatchJournal(starts.database)
        self.starts.runs.claim_gate = managed_claim_gate(starts.database, capacity)
        self.starts.runs.on_managed_stop = self.journal.record_stop
        self.preparing: asyncio.Task[None] | None = None
        self.started = asyncio.Event()
        self.next_revalidation = 0.0

    async def cancel_stopped(self) -> None:
        if not self.starts.database.may_have_managed_work:
            return
        async with self.starts.database.engine.connect() as connection:
            if not await self.journal.has_stopped_runs(connection):
                return
        async with self.starts.database.transaction() as tx:
            for row in await self.journal.stopped_runs(tx.connection):
                await self.starts.runs.request_cancel(tx, row, "The managed task was stopped.")
            tx.may_unblock_runs = True

    async def try_prepare(self, admission: AsyncExitStack) -> bool:
        if self.preparing is not None and not self.preparing.done():
            return False
        propagated = await self.journal.reconcile_source_page()
        reserved = await self.journal.reserve(self.capacity)
        if reserved:
            work = self._prepare(reserved, admission.pop_all())
        else:
            if asyncio.get_running_loop().time() < self.next_revalidation:
                return propagated
            ticket = await self.journal.next_revalidation(self.capacity)
            if ticket is None:
                return propagated
            work = self._revalidate(ticket, admission.pop_all())
        self.started.clear()
        self.preparing = asyncio.create_task(work)
        self.preparing.add_done_callback(self._finished)
        return True

    def _finished(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and task.exception() is not None:
            logger.error(
                "Workspace dispatch requires reconciliation (%s).", type(task.exception()).__name__
            )
        self.starts.database.run_queue_changed.set()

    async def _revalidate(self, ticket: SourceRevalidation, admission: AsyncExitStack) -> None:
        async with admission:
            self.started.set()
            try:
                runs = self.starts.runs
                prior = await runs.configuration(ticket.previous_run)
                request = TurnCreate.model_validate(
                    {
                        "input": {"content_blocks": [{"type": "text", "text": ticket.original}]},
                        "busy_action": "reject",
                        "development_action": "continue",
                        "development_id": ticket.development,
                        "model_ref": prior.model_ref,
                    }
                )

                async def prepare(session: Session, turn: TurnCreate) -> RunConfiguration:
                    configuration = await self.starts.resolver.prepare(session, turn)
                    require_configuration_routes(configuration, ticket.routes)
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
                            "content_blocks": [{"type": "text", "text": reserved.source.text}]
                        },
                    }
                )
                prepared = await self.starts.prepare_first(request)
                configuration = prepared.configuration
                require_configuration_routes(configuration, reserved.routes)
                prepared.session.title = " ".join(reserved.outcome.split())[:80]
                instruction = delegate_instruction(
                    reserved.source, b, reserved.outcome + reserved.file_instructions
                )
                async with self.starts.database.transaction() as tx:
                    await self.journal.validate(tx, reserved)
                    session, run = await self.starts.admit_first(tx, prepared, reserved.limit)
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
        if self.preparing is not None and not self.preparing.done():
            await self.started.wait()
            self.preparing.cancel()
            await asyncio.gather(self.preparing, return_exceptions=True)
