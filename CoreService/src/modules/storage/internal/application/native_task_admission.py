"""Publish a native task handover, its instruction and its Run-owned authority atomically."""

import logging
from collections.abc import Callable

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.task_constraints import ScopeInput
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.modules.contracts.api.coordination import (
    CoordinationInput,
    DelegatedInstruction,
    DelegationBinding,
)
from zeekagent.modules.contracts.api.run_model_routes import (
    issued_configuration_routes,
    require_configuration_routes,
)
from zeekagent.modules.storage.internal.application.history import HistoryService
from zeekagent.modules.storage.internal.persistence.hyperagent.adoptions import issue_run_grant
from zeekagent.modules.storage.internal.persistence.hyperagent.dispatch import (
    DispatchJournal,
    DispatchReservation,
)
from zeekagent.modules.storage.internal.persistence.resource_scope import require_session
from zeekagent.modules.storage.internal.persistence.run_repository import run_event
from zeekagent.modules.storage.internal.persistence.task_constraints import accept_scope_input
from zeekagent.modules.storage.internal.persistence.transactions import Transaction

logger = logging.getLogger(__name__)


class NativeTaskAdmission:
    def __init__(
        self,
        journal: DispatchJournal,
        history: HistoryService,
        delegate: Callable[[CoordinationInput, DelegationBinding, str], DelegatedInstruction],
    ) -> None:
        self.journal = journal
        self.history = history
        self.delegate = delegate

    async def deliver(
        self, tx: Transaction, reserved: DispatchReservation, session: str, run: str, turn: str
    ) -> None:
        instruction = self.delegate(reserved.source, reserved.binding, reserved.instruction_text)
        receipt = await self.journal.bind(tx, reserved, instruction, session, run)
        await self.history.record_message(
            tx,
            session,
            "coordinator",
            [ContentBlock(type="text", text=instruction.text)],
            agent_name="HyperAgent",
            turn_id=turn,
            source_ids=[reserved.source.input_id, receipt],
        )

    async def adopt_running(
        self, tx: Transaction, run: Run, configuration: RunConfiguration
    ) -> Run:
        reserved = await self.journal.reserve_live(tx, run)
        if reserved is None:
            return run
        try:
            # Keep the outer reservation so a failed delivery can be recorded without
            # losing the original native execution or publishing partial authority.
            async with tx.connection.begin_nested():
                return await self._publish_handover(tx, reserved, run, configuration)
        except ServiceError as error:
            reason = str(error.details.get("reason") or error.code.value)
        except Exception as error:
            logger.error("Live task handover could not be published (%s).", type(error).__name__)
            reason = "dispatch_preparation_failed"
        await self.journal.settle(tx, reserved.transition, reserved.token, "blocked", reason)
        return run

    async def _publish_handover(
        self,
        tx: Transaction,
        reserved: DispatchReservation,
        run: Run,
        configuration: RunConfiguration,
    ) -> Run:
        require_configuration_routes(configuration, reserved.routes)
        routes = issued_configuration_routes(configuration)
        if not configuration.task_scope_required or not configuration.model_binding or not routes:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The selected native task needs review.",
                409,
                details={"reason": "adoption_source_changed"},
            )
        session = await require_session(tx.connection, run.session_id, writable=True)
        limit = reserved.limit.model_copy()
        limit.authorized_permission = narrower_permission(
            limit.authorized_permission or limit.permission_level, session["permission_level"]
        )
        limit.permission_level = narrower_permission(
            limit.permission_level, limit.authorized_permission
        )
        limit.allowed_model_routes = routes
        limit.permission_epoch = 1
        adopted = await issue_run_grant(tx, run, limit)
        excerpts = await self.history.record_excerpts(
            tx, run.session_id, run.turn_id, reserved.passages
        )
        for message in excerpts:
            await accept_scope_input(
                tx.connection, adopted, ScopeInput(kind="user_excerpt", id=message, run_id=run.id)
            )
        await self.deliver(tx, reserved, run.session_id, run.id, run.turn_id)
        await run_event(
            tx,
            adopted,
            "run.status",
            {
                "status": adopted.status,
                "version": adopted.version,
                "reason": "Coordination mandate accepted.",
            },
            activity_subject=run.id,
        )
        return adopted
