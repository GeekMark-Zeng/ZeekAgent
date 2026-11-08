"""Recover incomplete model responses without dispatching partial tools or ending execution."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputError
from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import OutputBudgetPolicy, output_parameter
from zeekagent.domain.providers import ModelBinding
from zeekagent.modules.capabilities.models.api.provider_failures import truncated_response_errors


class OutputBudgetExceeded(ServiceError):
    def __init__(self, capacity: int, reported_tokens: int | None = None) -> None:
        explanation = (
            "The model reached its declared output capacity without completing the response. "
            if reported_tokens is not None and reported_tokens >= capacity
            else "The provider truncated the response before completion. The reported usage "
            "does not establish that the configured output capacity was reached. "
        )
        super().__init__(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            explanation
            + "No tool calls from the incomplete response were executed. Progress is retained.",
            422,
            details={
                "reason": "response_truncated",
                "output_budget_tokens": capacity,
                "reported_output_tokens": reported_tokens,
                "progress_retained": True,
            },
        )


def reported_output_tokens(message: Any) -> int | None:
    usage = message.usage_metadata if isinstance(message, AIMessage) else None
    value = usage.get("output_tokens") if usage else None
    return value if type(value) is int and value >= 0 else None


def truncation_context(capacity: int, reported_tokens: int | None) -> str:
    observed = (
        f"The provider reported {reported_tokens} output tokens in that response. "
        if reported_tokens is not None
        else "The provider did not report an output token count. "
    )
    return (
        f"The provider returned a truncated response although the request allowed {capacity} "
        "output tokens. "
        + observed
        + "The configured allowance is unchanged; a larger declared allowance does not "
        "guarantee that this provider will finish a large individual response. "
        "For file edits, split cohesive modules or use separate complete edit calls for chunks. "
        "Finish the full task across steps without reducing functionality or verification. "
    )


def output_truncated(message: AIMessage) -> bool:
    metadata = message.response_metadata
    incomplete = metadata.get("incomplete_details")
    return (
        isinstance(incomplete, dict) and incomplete.get("reason") == "max_output_tokens"
    ) or any(
        metadata.get(key) in {"length", "max_tokens", "MAX_TOKENS", "model_length"}
        for key in ("finish_reason", "stop_reason")
        if isinstance(metadata.get(key), str)
    )


def usable_response(response: ModelResponse[Any]) -> bool:
    if response.structured_response is not None:
        return True
    for message in response.result:
        if not isinstance(message, AIMessage):
            continue
        if message.text.strip() or message.tool_calls or message.invalid_tool_calls:
            return True
        if message.additional_kwargs.get("refusal"):
            return True
        if any(block.get("type") not in {"text", "reasoning"} for block in message.content_blocks):
            return True
    return False


def incomplete_response_error() -> ServiceError:
    return ServiceError(
        ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
        "The model returned no usable answer or tool call. Progress is retained; continue "
        "from the saved checkpoint or choose another model.",
        422,
        details={"reason": "model_response_incomplete", "progress_retained": True},
    )


class OutputBudgetMiddleware(AgentMiddleware[AgentState[Any], Any]):
    def __init__(self, bindings: list[ModelBinding], policy: OutputBudgetPolicy) -> None:
        self.bindings = {binding.model_ref: binding for binding in bindings}
        self.policy = policy

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        reference = (request.model.metadata or {}).get("zeek_model_ref")
        binding = self.bindings.get(reference) if isinstance(reference, str) else None
        if binding is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The model has no frozen output capability.", 409
            )
        capacity = binding.profile.max_output_tokens
        for attempt in range(2):
            missing_output = False
            reported_tokens = None
            settings = {
                name: value
                for name, value in request.model_settings.items()
                if name not in {"max_tokens", "max_output_tokens", "max_completion_tokens"}
            }
            settings[output_parameter(binding)] = capacity
            try:
                response = await handler(request.override(model_settings=settings))
            except (StructuredOutputError,) + truncated_response_errors() as error:
                message = getattr(error, "ai_message", None)
                reported_tokens = reported_output_tokens(message)
                truncated = isinstance(error, truncated_response_errors()) or (
                    isinstance(message, AIMessage)
                    and (
                        output_truncated(message)
                        or (
                            message.usage_metadata is not None
                            and message.usage_metadata["output_tokens"] >= capacity
                        )
                    )
                )
                if not truncated:
                    raise
                if attempt or not self.policy.recover_truncation:
                    raise OutputBudgetExceeded(capacity, reported_tokens) from error
            else:
                reported_tokens = next(
                    (
                        value
                        for message in reversed(response.result)
                        if (value := reported_output_tokens(message)) is not None
                    ),
                    None,
                )
                truncated = any(
                    output_truncated(message)
                    for message in response.result
                    if isinstance(message, AIMessage)
                )
                missing_output = not usable_response(response)
                if not truncated and not missing_output:
                    return response
                if attempt or not self.policy.recover_truncation:
                    if not truncated:
                        raise incomplete_response_error()
                    raise OutputBudgetExceeded(capacity, reported_tokens)
            request = request.override(
                messages=[
                    *request.messages,
                    HumanMessage(
                        content=(
                            "The previous response contained no answer or tool call; reasoning "
                            "alone cannot hand off unfinished work. Continue the current task "
                            "with a tool call, or a truthful answer if the work is ready "
                            "to hand off. "
                            if missing_output
                            else truncation_context(capacity, reported_tokens)
                        )
                        + "No tools from that incomplete response were executed. Keep completed "
                        "operations and their receipts; do not repeat them. Continue with one "
                        "bounded step: produce a smaller cohesive edit or the complete required "
                        "report. Preserve every acceptance criterion and the current permissions.",
                        additional_kwargs={"zeek_runtime_context": "output_recovery"},
                    ),
                ]
            )
        raise AssertionError("The bounded output recovery loop must return or raise.")
