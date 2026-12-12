"""Decode committed or user-reconciled MCP results with the same native type contracts."""

from __future__ import annotations

from typing import TYPE_CHECKING

from langchain_core.messages import ToolMessage
from pydantic import JsonValue

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.modules.capabilities.web.api.web_content import response_object

if TYPE_CHECKING:
    from mcp.types import CallToolResult, InputRequiredResult

    McpReceipt = ToolMessage | CallToolResult | InputRequiredResult


def receipt_artifact_id(operation: Operation, result: JsonValue) -> str:
    if not isinstance(result, dict):
        raise ValueError("An MCP receipt must identify a result artifact.")
    identifier = result.get("artifact_id")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("An MCP receipt requires an artifact identifier.")
    if operation.normalized_action.get("kind") == "mcp_round":
        if type(result.get("input_required")) is not bool:
            raise ValueError("An MCP round requires an explicit boolean result discriminator.")
    return identifier


def decode_receipt(operation: Operation, result: JsonValue, data: bytes) -> McpReceipt:
    receipt_artifact_id(operation, result)
    assert isinstance(result, dict)
    value = response_object(data)
    if operation.normalized_action.get("kind") == "mcp_tool":
        message = ToolMessage.model_validate(value)
        if message.name != operation.normalized_action.get("tool_id"):
            raise ValueError("The tool receipt names a different tool.")
        return message
    try:
        from mcp.types import CallToolResult, ElicitRequest, InputRequiredResult
    except ImportError as exc:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The MCP receipt decoder is unavailable.", 503
        ) from exc

    # Stored SDK dumps use field names; protocol JSON uses aliases. Accept both.
    marker = value.get("resultType", value.get("result_type"))
    if "resultType" in value and "result_type" in value and value["result_type"] != marker:
        raise ValueError("The MCP result contains conflicting type discriminators.")
    if result["input_required"]:
        if marker != "input_required":
            raise ValueError("An input-required receipt must identify its native type.")
        required = InputRequiredResult.model_validate(value)
        # The adapter only resumes elicitations, not sampling, roots, or state-only rounds.
        if not required.input_requests or any(
            not isinstance(request, ElicitRequest) for request in required.input_requests.values()
        ):
            raise ValueError("The MCP adapter cannot resume the supplied input requests.")
        return required
    if marker == "input_required":
        raise ValueError("The MCP result discriminator does not match its content.")
    return CallToolResult.model_validate(value)
