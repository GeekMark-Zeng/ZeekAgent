"""Keep bounded output-contract facts without retaining request or provider metadata bodies."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
from langchain_core.messages import AIMessage, BaseMessage

from zeekagent.domain.models import Diagnostic
from zeekagent.modules.capabilities.models.api.provider_transport import safe_transport_evidence

_contract: ContextVar[tuple[str, str] | None] = ContextVar("zeek_output_contract", default=None)
_name = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,79}\Z")
_finish_reasons = frozenset(
    {
        "stop",
        "length",
        "tool_calls",
        "function_call",
        "content_filter",
        "end_turn",
        "max_tokens",
        "stop_sequence",
        "tool_use",
        "pause_turn",
        "refusal",
        "error",
        "model_length",
        "eos_token",
        "STOP",
        "MAX_TOKENS",
        "SAFETY",
        "RECITATION",
        "MALFORMED_FUNCTION_CALL",
        "OTHER",
    }
)
_statuses = frozenset({"completed", "incomplete", "failed", "cancelled", "in_progress", "queued"})
_incomplete_reasons = frozenset({"max_output_tokens", "content_filter"})
LOCAL_JSON_INSTRUCTION = (
    "Use the available tools only when needed. When ready, return exactly one complete "
    "JSON object matching this schema. Preserve the original task constraints and observed "
    "facts. Do not claim work or authorization without evidence.\n"
)


@contextmanager
def observe_local_output_contract(name: str) -> Iterator[None]:
    token = _contract.set(("local", name))
    try:
        yield
    finally:
        _contract.reset(token)


@contextmanager
def observe_output_contract(
    strategy: ProviderStrategy[Any] | ToolStrategy[Any],
) -> Iterator[None]:
    if isinstance(strategy, ProviderStrategy):
        value = ("provider", strategy.schema_spec.name)
    else:
        value = ("tool", strategy.schema_specs[0].name)
    token = _contract.set(value)
    try:
        yield
    finally:
        _contract.reset(token)


def output_contract_diagnostic(
    parameters: dict[str, Any], messages: list[list[BaseMessage]] | None = None
) -> Diagnostic | None:
    selected = _contract.get()
    response_format = parameters.get("response_format")
    if not isinstance(response_format, dict):
        text = parameters.get("text")
        response_format = text.get("format") if isinstance(text, dict) else None
    tools = parameters.get("tools")
    tools = tools if isinstance(tools, list) else []
    if selected is not None and selected[0] == "local":
        if not any(
            message.type == "human"
            and isinstance(message.content, str)
            and message.content.startswith(LOCAL_JSON_INSTRUCTION)
            for group in messages or []
            for message in group
        ):
            return None
    elif isinstance(response_format, dict):
        selected = (
            "provider",
            selected[1] if selected and selected[0] == "provider" else "unavailable",
        )
    elif selected is None or selected[0] != "tool":
        return None
    elif not any(
        isinstance(tool, dict)
        and isinstance(tool.get("function", tool), dict)
        and tool.get("function", tool).get("name") == selected[1]
        for tool in tools
    ):
        # Nested plain summaries inherit async context, but not the enclosing model's bindings.
        return None
    strategy, name = selected or ("provider", "unavailable")
    details: dict[str, Any] = {
        "strategy": strategy,
        "format": "tool_call"
        if strategy == "tool"
        else "text_json"
        if strategy == "local"
        else "unavailable",
        "schema_name": name,
        "strict": None,
        "tools_count": len(tools),
        "observation_scope": "bound_model_parameters",
    }
    if strategy in {"provider", "local"} and isinstance(response_format, dict):
        kind = response_format.get("type")
        details["format"] = (
            kind if isinstance(kind, str) and kind in {"json_schema", "json_object"} else "other"
        )
        schema = response_format.get("json_schema", response_format)
        if isinstance(schema, dict):
            details["schema_name"] = schema.get("name", name)
            details["strict"] = schema.get("strict")
    elif strategy == "tool":
        for tool in tools:
            function = tool.get("function", tool) if isinstance(tool, dict) else None
            if isinstance(function, dict) and function.get("name") == name:
                details["strict"] = function.get("strict")
                break
        choice = parameters.get("tool_choice")
        if isinstance(choice, str) and choice in {"auto", "none", "any", "required"}:
            details["tool_choice"] = choice
        elif isinstance(choice, dict):
            details["tool_choice"] = "named"
    if strategy == "local":
        details["schema_validation"] = "local"
    schema_name = details["schema_name"]
    if not isinstance(schema_name, str) or _name.fullmatch(schema_name) is None:
        details["schema_name"] = "unavailable"
    if not isinstance(details["strict"], bool):
        details["strict"] = None
    return Diagnostic(
        code="model_output_contract",
        severity="info",
        message="The structured-output contract observed at the bound model callback. "
        "This records the requested format, not proof that the provider enforces it.",
        details=details,
    )


def output_completion_diagnostic(message: AIMessage) -> Diagnostic:
    details: dict[str, Any] = {
        "text_characters": len(message.text),
        "tool_call_count": len(message.tool_calls),
        "invalid_tool_call_count": len(message.invalid_tool_calls),
    }
    metadata = message.response_metadata
    transport = safe_transport_evidence(metadata.get("zeek_provider_transport"))
    if transport:
        details["provider_transport"] = transport
    for key, allowed in (
        ("finish_reason", _finish_reasons),
        ("stop_reason", _finish_reasons),
        ("status", _statuses),
    ):
        if key in metadata:
            value = metadata[key]
            details[key] = value if isinstance(value, str) and value in allowed else "other"
    incomplete = metadata.get("incomplete_details")
    if isinstance(incomplete, dict) and "reason" in incomplete:
        reason = incomplete["reason"]
        details["incomplete_reason"] = (
            reason if isinstance(reason, str) and reason in _incomplete_reasons else "other"
        )
    return Diagnostic(
        code="model_output_completion",
        severity="info",
        message="Observed output shape and allowlisted provider completion markers. "
        "An absent marker was not reported; completion does not mean schema validation passed.",
        details=details,
    )
