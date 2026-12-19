"""Map execution failures to public diagnostics without exposing provider payloads."""

from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    StructuredOutputError,
)
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.graph_budgets import (
    GraphStepBudgetExceeded,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import (
    is_context_overflow,
    overflow_diagnostic,
)
from zeekagent.adapters.models.api.provider_failures import (
    provider_failure_diagnostic,
    truncated_response_errors,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic


class StructuredStageFailure(Exception):
    """Carry a sanitized stage diagnostic through graph failure handling."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


def finalization_failure(primary: BaseException | None, cleanup: Exception) -> ServiceError:
    """Retain the safe primary cause while requiring execution-record reconciliation."""
    diagnostic = execution_failure_diagnostic(primary if primary is not None else cleanup)
    error = ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        diagnostic.message,
        409,
        details={
            **diagnostic.details,
            "recovery_required": True,
            "execution_error_code": diagnostic.code,
            "cleanup_error_code": execution_failure_diagnostic(cleanup).code,
        },
    )
    error.__cause__ = primary if primary is not None else cleanup
    return error


def execution_failure_diagnostic(error: BaseException) -> Diagnostic:
    if isinstance(error, GraphRecursionError):
        details: dict[str, JsonValue] = {
            "reason": "graph_step_budget_exhausted",
            "resume_required": True,
        }
        if isinstance(error, GraphStepBudgetExceeded):
            details.update(scope=error.scope, step_limit=error.limit)
        return Diagnostic(
            code="graph_step_budget_exhausted",
            severity="warning",
            message=(
                f"The {error.scope} execution segment reached its "
                f"{error.limit}-step safety budget. "
                if isinstance(error, GraphStepBudgetExceeded)
                else "Graph execution reached its step safety budget. "
            )
            + "Progress and completed operation records are retained. Review the last checkpoint "
            "and reconcile unknown results before continuing; do not restart completed work. "
            "This is a step limit, not a runtime timeout.",
            details=details,
        )
    if isinstance(error, StructuredStageFailure):
        return error.diagnostic
    if is_context_overflow(error):
        return overflow_diagnostic(error)
    if isinstance(error, (StructuredOutputError, *truncated_response_errors())):
        reason = "invalid_response"
        message = (
            "The model returned an invalid structured response. Retry the run or select a model "
            "that reliably supports structured output."
        )
        output = getattr(error, "ai_message", None)
        metadata = output.response_metadata if isinstance(output, AIMessage) else {}
        incomplete = metadata.get("incomplete_details")
        if (
            (isinstance(incomplete, dict) and incomplete.get("reason") == "max_output_tokens")
            or isinstance(error, truncated_response_errors())
            or any(
                isinstance(value, str) and value in {"length", "max_tokens"}
                for value in (metadata.get("finish_reason"), metadata.get("stop_reason"))
            )
        ):
            reason = "response_truncated"
            message = (
                "The model reached its output token limit before completing the required "
                "structured response. Select a model with greater output capacity or continue "
                "with a smaller complete step from the saved checkpoint."
            )
        elif isinstance(error, MultipleStructuredOutputsError):
            reason = "multiple_responses"
            message = (
                "The model returned multiple structured responses when one was required. "
                "Retry the run or select another model."
            )
        return Diagnostic(
            code="model_structured_output_invalid",
            severity="error",
            message=message,
            details={"reason": reason},
        )
    if isinstance(error, ServiceError):
        return Diagnostic(
            code=error.code,
            severity="error",
            message=error.message,
            details=error.details,
        )
    if diagnostic := provider_failure_diagnostic(error):
        return diagnostic
    return Diagnostic(code="graph_failed", severity="error", message="Graph execution failed.")
