"""Bound summary-format recovery without allowing execution tools or relaxing schemas."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import (
    StructuredOutputError,
    StructuredOutputValidationError,
    ToolStrategy,
)
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from zeekagent.adapters.engines.langgraph.execution.api.failure_diagnostics import (
    StructuredStageFailure,
    execution_failure_diagnostic,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_contract_diagnostics import (
    observe_output_contract,
)
from zeekagent.adapters.engines.langgraph.execution.api.response_completion import TruncatedResponse
from zeekagent.adapters.engines.langgraph.execution.api.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.engines.langgraph.execution.api.validated_json import validated_json
from zeekagent.adapters.models.api.provider_failures import truncated_response_errors
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.models import Diagnostic


class InvalidSummary(ValueError):
    """The local summary schema was not satisfied."""


def summary_format_errors() -> tuple[type[BaseException], ...]:
    return (
        TruncatedResponse,
        StructuredOutputError,
        *truncated_response_errors(),
        OutputParserException,
        InvalidSummary,
    )


def validate_summary(value: Any) -> ConversationSummary:
    try:
        return ConversationSummary.model_validate(value)
    except ValidationError:
        raise InvalidSummary("The summary did not satisfy its schema.") from None


def summary_failure_reason(error: BaseException) -> str:
    return str(execution_failure_diagnostic(error).details.get("reason", "invalid_response"))


class SummaryGenerationFailure(StructuredStageFailure):
    def __init__(self, error: BaseException) -> None:
        super().__init__(
            Diagnostic(
                code="context_summary_invalid",
                severity="error",
                message="Context summarization did not return a valid document after one format "
                "retry. Original history and completed work remain saved.",
                details={
                    "stage": "context_summary",
                    "reason": summary_failure_reason(error),
                    "formatting_retries": 1,
                },
            )
        )


class SummaryOutputFormat(StructuredOutputFormat):
    def __init__(self, *, repair: bool) -> None:
        super().__init__(ConversationSummary, repair_locally=False)
        self.repair = repair

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        capabilities = (request.model.metadata or {}).get("zeek_capabilities")
        if self.repair and isinstance(capabilities, dict):
            response = await validated_json(
                request,
                handler,
                self.schema,
                json_mode=capabilities.get("json_mode") is True,
                report_recovery=True,
            )
        elif (
            self.repair
            and (request.model.profile or {}).get("tool_calling") is True
            and not (request.model.metadata or {}).get("zeek_capabilities")
        ):
            strategy = ToolStrategy(ConversationSummary, handle_errors=False)
            with observe_output_contract(strategy):
                response = await handler(request.override(response_format=strategy, tools=[]))
        else:
            response = await super().awrap_model_call(request, handler)
        try:
            result = validate_summary(response.structured_response)
        except InvalidSummary as error:
            output = next(
                (
                    message
                    for message in reversed(response.result)
                    if isinstance(message, AIMessage)
                ),
                AIMessage(content=""),
            )
            raise StructuredOutputValidationError("ConversationSummary", error, output) from error
        return ModelResponse(
            result=response.result, structured_response=result.model_dump(mode="json")
        )
