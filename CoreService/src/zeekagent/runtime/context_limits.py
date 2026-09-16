"""Estimate complete native inputs and stop oversized requests before dispatch."""

from dataclasses import dataclass
from typing import Any

from langchain_core.exceptions import ContextOverflowError
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.messages.utils import count_tokens_approximately
from pydantic import JsonValue, TypeAdapter

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json


class ContextInputLimit(ServiceError):
    def __init__(self, model_ref: str, estimated: int, limit: int) -> None:
        super().__init__(
            ErrorCode.CAPACITY_EXCEEDED,
            f"Estimated input for {model_ref} is {estimated} tokens; its available input limit "
            f"is {limit}. Reduce the context or use a model with a larger input limit.",
            413,
            details={
                "reason": "context_input_limit",
                "model_ref": model_ref,
                "estimated_input_tokens": estimated,
                "max_input_tokens": limit,
            },
        )


def is_context_overflow(error: BaseException | None) -> bool:
    return isinstance(
        error,
        (
            ContextInputLimit,
            ContextProjectionLimit,
            ContextOverflowError,
            ProtectedContextIncompatible,
        ),
    )


class ProtectedContextIncompatible(ServiceError):
    def __init__(self, identifiers: list[str]) -> None:
        super().__init__(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            "The selected model cannot represent pinned context. Choose a compatible model "
            "or explicitly unpin the source.",
            422,
            details={
                "reason": "protected_context_incompatible",
                "message_ids": [identifier for identifier in identifiers],
            },
        )


class ContextProjectionLimit(ServiceError):
    def __init__(self, message: str, limit_bytes: int):
        super().__init__(
            ErrorCode.PAYLOAD_TOO_LARGE,
            message,
            413,
            details={"reason": "context_projection_limit", "limit_bytes": limit_bytes},
        )


def overflow_diagnostic(error: BaseException) -> Diagnostic:
    if isinstance(error, ProtectedContextIncompatible):
        return Diagnostic(
            code="protected_context_incompatible",
            severity="error",
            message=error.message,
            details=error.details,
        )
    if isinstance(error, ContextProjectionLimit):
        return Diagnostic(
            code="context_projection_limit",
            severity="error",
            message=error.message,
            details=error.details,
        )
    return Diagnostic(
        code="context_input_limit"
        if isinstance(error, ContextInputLimit)
        else "provider_context_overflow",
        message=error.message
        if isinstance(error, ContextInputLimit)
        else "The provider rejected the model input as exceeding its context limit.",
        severity="error",
        details=error.details if isinstance(error, ContextInputLimit) else {},
    )


@dataclass(frozen=True)
class InputEstimate:
    per_request: tuple[int, ...]
    message_tokens: int
    tool_tokens: int
    format_tokens: int
    system_tokens: int = 0
    tool_names: tuple[str, ...] = ()
    tools_parameter_present: bool = False

    @property
    def total(self) -> int:
        return sum(self.per_request)

    def diagnostic(self) -> Diagnostic:
        return Diagnostic(
            code="context_token_estimate",
            severity="info",
            message="Input tokens are estimated locally, including tools and response format. "
            "Image costs use a fixed estimate; provider accounting can differ.",
            details={
                "estimator": "langchain_count_tokens_approximately",
                "message_tokens": self.message_tokens,
                "system_tokens": self.system_tokens,
                "conversation_tokens": self.message_tokens - self.system_tokens,
                "tool_tokens": self.tool_tokens,
                "tool_names": list(self.tool_names),
                "tools_parameter_present": self.tools_parameter_present,
                "accounting_scope": "observed_request_estimate_not_provider_billing",
                "response_format_tokens": self.format_tokens,
                "tokens_per_image": 85,
            },
        )


def estimate_input(groups: list[list[BaseMessage]], parameters: dict[str, Any]) -> InputEstimate:
    tools = parameters.get("tools")
    schema = parameters.get("response_format")
    if isinstance(schema, type):
        schema = TypeAdapter(schema).json_schema()
    schema_value: JsonValue = TypeAdapter(JsonValue).validate_python(schema)
    format_tokens = (
        count_tokens_approximately([SystemMessage(content=canonical_json(schema_value))])
        if schema is not None
        else 0
    )
    message_tokens = 0
    system_tokens = 0
    tool_tokens = 0
    totals = []
    for messages in groups:
        counted = []
        for message in messages:
            if isinstance(message, AIMessage) and isinstance(message.content, list):
                # The pinned estimator assumes list content already embeds tool calls.
                # Add missing calls only to the counting view, never to provider input.
                represented = {
                    block.get("id")
                    for block in message.content
                    if isinstance(block, dict) and block.get("type") in {"tool_call", "tool_use"}
                }
                extra = [
                    {"type": "tool_call", **call}
                    for call in message.tool_calls
                    if call.get("id") not in represented
                ]
                if extra:
                    message = message.model_copy(update={"content": [*message.content, *extra]})
            counted.append(message)
        plain = count_tokens_approximately(counted)
        complete = count_tokens_approximately(counted, tools=tools)
        message_tokens += plain
        system = [message for message in counted if isinstance(message, SystemMessage)]
        system_tokens += min(plain, count_tokens_approximately(system)) if system else 0
        tool_tokens += complete - plain
        totals.append(complete + format_tokens)
    names = []
    for tool in tools or []:
        definition = tool.get("function", tool) if isinstance(tool, dict) else tool
        name = (
            definition.get("name") if isinstance(definition, dict) else getattr(tool, "name", None)
        )
        if isinstance(name, str) and name not in names:
            names.append(name)
    return InputEstimate(
        tuple(totals),
        message_tokens,
        tool_tokens,
        format_tokens * len(groups),
        system_tokens,
        tuple(names),
        "tools" in parameters,
    )
