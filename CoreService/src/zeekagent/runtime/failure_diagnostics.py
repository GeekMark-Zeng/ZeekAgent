"""Map execution failures to public diagnostics without exposing provider payloads."""

from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    StructuredOutputError,
)
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage
from openai import LengthFinishReasonError

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.runtime.context_limits import is_context_overflow, overflow_diagnostic


class StructuredStageFailure(Exception):
    """Carry a sanitized stage diagnostic through graph failure handling."""

    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


def execution_failure_diagnostic(error: BaseException) -> Diagnostic:
    if isinstance(error, StructuredStageFailure):
        return error.diagnostic
    if is_context_overflow(error):
        return overflow_diagnostic(error)
    if isinstance(error, (StructuredOutputError, LengthFinishReasonError)):
        reason = "invalid_response"
        message = (
            "The model returned an invalid structured response. Retry the run or select a model "
            "that reliably supports structured output."
        )
        output = getattr(error, "ai_message", None)
        metadata = output.response_metadata if isinstance(output, AIMessage) else {}
        if isinstance(error, LengthFinishReasonError) or any(
            isinstance(value, str) and value in {"length", "max_tokens"}
            for value in (metadata.get("finish_reason"), metadata.get("stop_reason"))
        ):
            reason = "response_truncated"
            message = (
                "The model reached its output token limit before completing the required "
                "structured response. Increase this stage's output budget or select another "
                "model, then retry the run."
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
    if isinstance(error, ModelError):
        return Diagnostic(
            code="model_request_failed",
            severity="error",
            message="The model request failed.",
        )
    return Diagnostic(code="graph_failed", severity="error", message="Graph execution failed.")
