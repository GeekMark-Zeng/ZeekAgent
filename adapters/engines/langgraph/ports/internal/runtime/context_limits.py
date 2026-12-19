"""Estimate complete native inputs and stop oversized requests before dispatch."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.exceptions import ContextOverflowError, ModelInvalidRequestError
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.messages.utils import count_tokens_approximately
from pydantic import JsonValue, TypeAdapter

from zeekagent.domain.context_calibration import (
    BOOTSTRAP_IMAGE_TOKENS,
    ImageCalibration,
    ImageInputs,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json

_JSON_VALUE: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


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
    if isinstance(error, ModelInvalidRequestError) and getattr(error, "status_code", None) == 400:
        # Some native clients keep the provider code only in the structured HTTP error.
        body = getattr(error, "body", None)
        if isinstance(body, dict):
            body = body.get("error", body)
            if isinstance(body, dict) and any(
                body.get(field) == "context_length_exceeded" for field in ("code", "type")
            ):
                return True
    return isinstance(
        error,
        (
            ContextInputLimit,
            ContextProjectionLimit,
            ContextOverflowError,
        ),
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
    image_inputs: ImageInputs = field(default_factory=dict)
    image_adjustment: int = 0
    tool_result_tokens: int | None = None

    @property
    def total(self) -> int:
        return sum(self.per_request) + self.image_adjustment

    def diagnostic(self) -> Diagnostic:
        return Diagnostic(
            code="context_token_estimate",
            severity="info",
            message="Input tokens are estimated locally, including tools and response format. "
            "Inline image estimates use matching route observations when available.",
            details={
                "estimator": "langchain_count_tokens_approximately",
                "message_tokens": self.message_tokens + self.image_adjustment,
                "system_tokens": self.system_tokens,
                "conversation_tokens": self.message_tokens
                - self.system_tokens
                + self.image_adjustment,
                "tool_tokens": self.tool_tokens,
                "tool_result_tokens": self.tool_result_tokens,
                "tool_names": list(self.tool_names),
                "tools_parameter_present": self.tools_parameter_present,
                "accounting_scope": "observed_request_estimate_not_provider_billing",
                "response_format_tokens": self.format_tokens,
                "bootstrap_tokens_per_image": BOOTSTRAP_IMAGE_TOKENS,
                "inline_image_count": sum(n for n, _ in self.image_inputs.values()),
                "inline_image_encoded_chars": sum(n for _, n in self.image_inputs.values()),
                "image_token_adjustment": self.image_adjustment,
            },
        )


def inline_image_inputs(messages: Sequence[BaseMessage]) -> ImageInputs:
    inputs: ImageInputs = {}
    for message in messages:
        if not isinstance(message.content, list):
            continue
        for block in message.content:
            if not isinstance(block, dict) or block.get("type") != "image_url":
                continue
            image = block.get("image_url")
            url = image.get("url") if isinstance(image, dict) else image
            if not isinstance(url, str) or not url.startswith("data:image/"):
                continue
            boundary = url.find(",", 0, 128)
            if boundary < 0 or not url[:boundary].endswith(";base64"):
                continue
            carrier = "tool" if isinstance(message, ToolMessage) else "input"
            detail = image.get("detail", "auto") if isinstance(image, dict) else "auto"
            key = f"{carrier}/{url[5 : boundary - 7]}/{detail}"
            count, chars = inputs.get(key, (0, 0))
            inputs[key] = count + 1, chars + len(url) - boundary - 1
    return inputs


def estimate_input(
    groups: list[list[BaseMessage]],
    parameters: dict[str, Any],
    *,
    image_calibration: ImageCalibration | None = None,
    measure_results: bool = False,
) -> InputEstimate:
    tools = parameters.get("tools")
    schema = parameters.get("response_format")
    if isinstance(schema, type):
        schema = TypeAdapter(schema).json_schema()
    format_tokens = 0
    if schema is not None:
        schema_value = _JSON_VALUE.validate_python(schema)
        format_tokens = count_tokens_approximately(
            [SystemMessage(content=canonical_json(schema_value))]
        )
    message_tokens = 0
    system_tokens = 0
    tool_tokens = 0
    result_tokens = 0
    totals = []
    images: ImageInputs = {}
    for messages in groups:
        for key, (count, chars) in inline_image_inputs(messages).items():
            n, size = images.get(key, (0, 0))
            images[key] = n + count, size + chars
        counted = []
        for message in messages:
            if isinstance(message, AIMessage) and message.additional_kwargs.get(
                "zeek_native_reasoning"
            ):
                reasoning = message.additional_kwargs.get("reasoning_content")
                content = (
                    message.content
                    if isinstance(message.content, list)
                    else [{"type": "text", "text": message.content}]
                )
                if isinstance(reasoning, str) and not any(
                    isinstance(block, dict) and block.get("type") in {"reasoning", "thinking"}
                    for block in content
                ):
                    message = message.model_copy(
                        update={"content": [*content, {"type": "text", "text": reasoning}]}
                    )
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
        complete = count_tokens_approximately(counted, tools=tools) if tools else plain
        message_tokens += plain
        system = [message for message in counted if isinstance(message, SystemMessage)]
        if len(system) == len(counted):
            system_tokens += plain
        elif system:
            system_tokens += min(plain, count_tokens_approximately(system))
        # Attribute only the actual dispatch. Capacity preflights need no breakdown.
        if measure_results:
            results = [item for item in counted if isinstance(item, ToolMessage)]
            if results:
                result_tokens += count_tokens_approximately(results)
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
    adjustment = image_calibration.adjustment(images) if image_calibration else 0
    if measure_results and image_calibration:
        result_tokens += image_calibration.adjustment(
            {k: v for k, v in images.items() if k.startswith("tool/")}
        )
    return InputEstimate(
        tuple(totals),
        message_tokens,
        tool_tokens,
        format_tokens * len(groups),
        system_tokens,
        tuple(names),
        "tools" in parameters,
        images,
        adjustment,
        min(message_tokens - system_tokens + adjustment, result_tokens)
        if measure_results
        else None,
    )
