"""Extract an allowlisted diagnostic from SDK errors without exporting provider text."""

from enum import IntEnum
from typing import Any

PARAMETERS = frozenset(
    {
        "tool_choice",
        "tools",
        "response_format",
        "reasoning_effort",
        "thinking",
        "strict",
        "parallel_tool_calls",
        "max_tokens",
        "max_completion_tokens",
        "max_output_tokens",
        "temperature",
        "top_p",
        "messages",
        "model",
        "reasoning_content",
        "output_config",
    }
)
REASONS = frozenset(
    {
        "unsupported_tool_choice",
        "unsupported_parameter",
        "invalid_json_schema",
        "unsupported_reasoning_effort",
        "output_limit_invalid",
        "context_limit_exceeded",
        "sdk_worker_inactive",
        "sdk_worker_disconnected",
        "missing_native_history",
    }
)


def visible_cause(error: BaseException) -> BaseException | None:
    return error.__cause__ or (None if error.__suppress_context__ else error.__context__)


def safe_frame_details(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    status = value.get("http_status")
    if type(status) is int and 400 <= status <= 599:
        result["http_status"] = status
    if isinstance(value.get("parameter"), str) and value["parameter"] in PARAMETERS:
        result["parameter"] = value["parameter"]
    if isinstance(value.get("reason"), str) and value["reason"] in REASONS:
        result["reason"] = value["reason"]
    if result.get("reason") in {"sdk_worker_inactive", "sdk_worker_disconnected"}:
        if isinstance(value.get("phase"), str) and value["phase"] in {"startup", "stream"}:
            result["phase"] = value["phase"]
        timeout = value.get("timeout_seconds")
        if (
            isinstance(timeout, (int, float))
            and not isinstance(timeout, bool)
            and 0 < timeout < float("inf")
        ):
            result["timeout_seconds"] = timeout
    return result


def native_error_fields(error: BaseException) -> tuple[Any, Any]:
    response = getattr(error, "response", None)
    statuses = [getattr(error, name, None) for name in ("status_code", "code", "status")]
    statuses.append(getattr(response, "status_code", None))
    if isinstance(response, dict):
        metadata = response.get("ResponseMetadata")
        if isinstance(metadata, dict):
            statuses.append(metadata.get("HTTPStatusCode"))
    status = next(
        (
            int(item)
            for item in statuses
            if (type(item) is int or isinstance(item, IntEnum)) and 400 <= item <= 599
        ),
        None,
    )
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        body = getattr(error, "response_json", None)
    if not isinstance(body, dict) and isinstance(response, dict):
        body = response
    if isinstance(body, dict):
        body = body.get("error", body.get("Error", body))
    if not isinstance(body, dict):
        body = {"message": getattr(error, "message", None)}
    return status, body


def safe_error_details(error: BaseException) -> dict[str, Any]:
    result: dict[str, Any] = {}
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen and len(seen) < 16:
        seen.add(id(current))
        result.update(safe_frame_details(getattr(current, "zeek_details", None)))
        status, body = native_error_fields(current)
        if type(status) is int and 400 <= status <= 599:
            result.setdefault("http_status", status)
        if isinstance(body, dict):
            if result.get("http_status") == 400 and any(
                body.get(key) == "context_length_exceeded" for key in ("code", "type")
            ):
                # New clients can omit the provider code from the exception text.
                result["reason"] = "context_limit_exceeded"
                break
            parameter = body.get("param")
            if isinstance(parameter, str) and parameter in PARAMETERS:
                result["parameter"] = parameter
            message = body.get("message", body.get("Message"))
            if isinstance(message, str):
                text = message[:4096].casefold()
                unsupported = any(
                    word in text for word in ("not support", "unsupported", "unknown parameter")
                )
                mentioned = [name for name in PARAMETERS if name in text]
                if unsupported and len(mentioned) == 1:
                    result.setdefault("parameter", mentioned[0])
                if unsupported and "tool_choice" in text:
                    result.update(reason="unsupported_tool_choice", parameter="tool_choice")
                elif "reasoning_content" in text and any(
                    word in text for word in ("must be passed back", "missing", "required")
                ):
                    result.update(reason="missing_native_history", parameter="reasoning_content")
                elif "schema" in text and any(
                    word in text for word in ("invalid", "not support", "unsupported")
                ):
                    result["reason"] = "invalid_json_schema"
                elif unsupported and result.get("parameter"):
                    result["reason"] = "unsupported_parameter"
        current = visible_cause(current)
    return safe_frame_details(result)
