"""Recognize an unambiguous report payload sent to the coordination-only endpoint."""

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain_core.messages import AIMessage, ToolMessage


def misrouted_completion(message: AIMessage, schema: dict[str, Any]) -> dict[str, Any] | None:
    if message.invalid_tool_calls or len(message.tool_calls) != 1:
        return None
    call = message.tool_calls[0]
    if call["name"] != "report_agent_blocked":
        return None
    arguments = call["args"]
    if {"message", "reason", "conflicting_requirements"} & arguments.keys():
        return None
    if not Draft202012Validator(schema).is_valid(arguments):
        return None
    return deepcopy(dict(call))


def completion_acknowledgment(call: dict[str, Any], report_name: str) -> ToolMessage:
    return ToolMessage(
        content="The complete report was submitted to the coordination endpoint. Its data was "
        "retained for the declared report validators; no coordinator request or action executed.",
        name=call["name"],
        tool_call_id=call["id"],
        additional_kwargs={
            "zeek_report_channel_recovery": {
                "original_tool_name": call["name"],
                "report_name": report_name,
            }
        },
    )
