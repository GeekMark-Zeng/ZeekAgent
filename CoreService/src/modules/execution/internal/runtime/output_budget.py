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
    def __init__(self, capacity: int) -> None:
        super().__init__(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            "The model reached its declared output capacity without completing the response. "
            "No tool calls from the incomplete response were executed.",
            422,
            details={"reason": "response_truncated", "output_budget_tokens": capacity},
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
                    raise OutputBudgetExceeded(capacity) from error
            else:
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
                    raise OutputBudgetExceeded(capacity)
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
                            else "The previous response reached the model's output capacity. "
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
