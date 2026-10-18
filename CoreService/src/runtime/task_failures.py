"""Return exhausted specialist model failures to their owner as bounded diagnostics."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langgraph.errors import GraphInterrupt
from sqlalchemy import select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.persistence.operation_tables import operations
from zeekagent.persistence.process_tables import processes
from zeekagent.runtime.failure_diagnostics import (
    StructuredStageFailure,
    execution_failure_diagnostic,
)
from zeekagent.runtime.mode_handoff_guard import ModeHandoffBoundary

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


class TaskModelFailure(StructuredStageFailure):
    def __init__(self, diagnostic: Diagnostic, result: dict[str, Any] | None = None) -> None:
        super().__init__(diagnostic)
        self.result = result or {}
        self.invocation_id = self.result.get("invocation_id")


class TaskFailureBoundary(AgentMiddleware[AgentState[Any], Any]):
    """Wrap model recovery, not tool execution or cancellation/control boundaries."""

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        try:
            return await handler(request)
        except (ServiceError, GraphInterrupt, ModeHandoffBoundary):
            raise
        except Exception as error:
            cause: BaseException | None = error
            visited: set[int] = set()
            while cause is not None and id(cause) not in visited:
                visited.add(id(cause))
                if isinstance(
                    cause,
                    (asyncio.CancelledError, ServiceError, GraphInterrupt, ModeHandoffBoundary),
                ):
                    raise cause from None
                cause = cause.__cause__ or cause.__context__
            diagnostic = execution_failure_diagnostic(error)
            if diagnostic.code == "graph_failed":
                diagnostic = Diagnostic(
                    code="specialist_model_failed",
                    severity="error",
                    message="The specialist could not complete its model response. "
                    "Completed work is retained; the parent must review evidence and "
                    "choose the next strategy.",
                    details={"exception_type": type(error).__name__[:128]},
                )
            raise TaskModelFailure(diagnostic) from error


async def settle_failed_task(parent: "FileToolMiddleware", invocation_id: str) -> None:
    await parent.processes.wait_invocation(invocation_id)
    async with parent.journal.database.engine.connect() as connection:
        unsettled = await connection.scalar(
            select(operations.c.id)
            .where(
                operations.c.snapshot_json["invocation_id"].as_string() == invocation_id,
                operations.c.status.in_(["running", "unknown"]),
            )
            .limit(1)
        )
        pending_process = await connection.scalar(
            select(processes.c.id)
            .where(
                processes.c.snapshot_json["invocation_id"].as_string() == invocation_id,
                processes.c.status.not_in(["exited", "failed"]),
            )
            .limit(1)
        )
    if unsettled or pending_process:
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Reconcile the specialist's unfinished effects before choosing another execution.",
            409,
            details={"invocation_id": invocation_id, "recovery_required": True},
        )
