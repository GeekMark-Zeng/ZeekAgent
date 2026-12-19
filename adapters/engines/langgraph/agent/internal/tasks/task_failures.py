"""Return exhausted specialist model failures to their owner as bounded diagnostics."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langgraph.errors import GraphInterrupt
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.failure_diagnostics import (
    execution_failure_diagnostic,
)
from zeekagent.adapters.engines.langgraph.execution.api.task_errors import (
    TaskModelFailure as TaskModelFailure,
)
from zeekagent.adapters.models.api.provider_failures import provider_failure_diagnostic
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


class TaskFailureBoundary(AgentMiddleware[AgentState[Any], Any]):
    """Wrap model recovery, not tool execution or cancellation/control boundaries."""

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        try:
            return await handler(request)
        except ServiceError as error:
            if (
                error.code == ErrorCode.DEPENDENCY_UNAVAILABLE
                and error.details.get("external_request_exhausted") is True
                and error.__cause__ is not None
                and (diagnostic := provider_failure_diagnostic(error.__cause__)) is not None
                and diagnostic.code.startswith(("model_", "sdk_worker_"))
            ):
                # Exhausted child model I/O is a settled failure for its owner to handle.
                # Permission, cancellation and unknown-effect boundaries still propagate.
                raise TaskModelFailure(
                    diagnostic.model_copy(
                        update={
                            "message": error.message,
                            "details": {
                                **diagnostic.details,
                                "external_request_exhausted": True,
                                "resume_required": True,
                                "retry_count": error.details.get("retry_count"),
                                "max_retries": error.details.get("max_retries"),
                            },
                        }
                    )
                ) from error
            raise
        except GraphInterrupt:
            raise
        except Exception as error:
            cause: BaseException | None = error
            visited: set[int] = set()
            while cause is not None and id(cause) not in visited:
                visited.add(id(cause))
                if isinstance(
                    cause,
                    (asyncio.CancelledError, ServiceError, GraphInterrupt),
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
