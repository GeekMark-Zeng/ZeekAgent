"""Enforce native capacity and recover truncated responses without dispatching partial tools."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.structured_output import StructuredOutputError
from langchain_core.messages import AIMessage, HumanMessage
from openai import LengthFinishReasonError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.model_budgets import OutputBudgetPolicy, output_parameter
from zeekagent.domain.providers import ModelBinding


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
            settings = {
                name: value
                for name, value in request.model_settings.items()
                if name not in {"max_tokens", "max_output_tokens", "max_completion_tokens"}
            }
            settings[output_parameter(binding)] = capacity
            try:
                response = await handler(request.override(model_settings=settings))
            except (StructuredOutputError, LengthFinishReasonError) as error:
                message = getattr(error, "ai_message", None)
                truncated = isinstance(error, LengthFinishReasonError) or (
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
                if not any(
                    output_truncated(message)
                    for message in response.result
                    if isinstance(message, AIMessage)
                ):
                    return response
                if attempt or not self.policy.recover_truncation:
                    raise OutputBudgetExceeded(capacity)
            request = request.override(
                messages=[
                    *request.messages,
                    HumanMessage(
                        content="The previous response reached the model's output capacity. "
                        "No tools from that incomplete response were executed. Keep completed "
                        "operations and their receipts; do not repeat them. Continue with one "
                        "bounded step: produce a smaller cohesive edit or the complete required "
                        "report. Preserve every acceptance criterion and the current permissions.",
                        additional_kwargs={"zeek_runtime_context": "output_recovery"},
                    ),
                ]
            )
        raise AssertionError("The bounded output recovery loop must return or raise.")
