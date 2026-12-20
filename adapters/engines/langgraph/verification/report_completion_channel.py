"""Route formal reports and actual coordination requests without repeating investigation."""

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.execution.api.response_completion import (
    output_truncated,
    usable_response,
)
from zeekagent.verification.verification_recovery import SOURCE_INSPECTION_TOOLS


def inspection_verdict_request(
    request: ModelRequest[Any], response: ModelResponse[Any]
) -> ModelRequest[Any] | None:
    """An empty post-read turn has no verdict to format. Ask once on the original observations."""
    if usable_response(response) or not any(
        isinstance(m, ToolMessage) and m.name in SOURCE_INSPECTION_TOOLS and m.status == "success"
        for m in request.messages
    ):
        return None
    for message in response.result:
        if not isinstance(message, AIMessage):
            continue
        if (
            output_truncated(message)
            or any(
                message.response_metadata.get(key) not in (None, "stop", "end_turn", "completed")
                for key in ("finish_reason", "stop_reason")
            )
            or message.response_metadata.get("incomplete_details")
        ):
            return None
    return request.override(
        tools=[],
        messages=[
            *request.messages,
            HumanMessage(
                content=(
                    "The inspection returned no decision. Make your independent verification "
                    "decision now from this invocation's original assignment and actual tool "
                    "observations. Return the formal report. A missing source or unsupported "
                    "outcome must stay blocked. No new execution is available for this decision."
                )
            ),
        ],
    )


def misrouted_completion(message: AIMessage, schema: dict[str, Any]) -> dict[str, Any] | None:
    if message.invalid_tool_calls or len(message.tool_calls) != 1:
        return None
    call = message.tool_calls[0]
    if call["name"] != "report_agent_blocked":
        return None
    arguments = call["args"]
    if {"message", "reason", "missing_fact", "conflicting_requirements"} & arguments.keys():
        return None
    if not Draft202012Validator(schema).is_valid(arguments):
        # A verifier can choose the wrong endpoint and misformat a nested observation
        # in the same response. Send this envelope to the normal report validators.
        # Recognizing the destination does not validate its contents or grant a pass.
        report_fields = {
            "status",
            "summary",
            "findings",
            "dependency_paths",
            "process_ids",
            "user_answer",
        }
        properties = schema.get("properties", {})
        items = arguments.get("acceptance_items")
        if (
            "acceptance_items" not in properties
            or not report_fields <= arguments.keys() <= properties.keys()
            or not isinstance(items, list)
            or not any(isinstance(item, dict) and "assertions" in item for item in items)
            or arguments.get("status") not in ("passed", "failed", "blocked", "skipped")
            or arguments.get("status") == "passed"
            and not arguments.get("user_answer")
        ):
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


def _tool_name(tool: Any) -> str | None:
    if isinstance(tool, dict):
        return (tool.get("function") or tool).get("name")
    return getattr(tool, "name", None)


def unspecified_review_handoff(message: AIMessage) -> bool:
    if message.invalid_tool_calls or len(message.tool_calls) != 1:
        return False
    call = message.tool_calls[0]
    args = call["args"]
    return (
        call["name"] == "report_agent_blocked"
        and bool(args.get("message"))
        and args.get("reason", "missing_fact") == "missing_fact"
        and not str(args.get("missing_fact") or "").strip()
        and not set(args) - {"message", "missing_fact", "reason", "conflicting_requirements"}
    )


def review_handoff_request(
    request: ModelRequest[Any], response: ModelResponse[Any], output: AIMessage
) -> tuple[ModelRequest[Any], list[Any]] | None:
    """Do not interrupt a managed review on a status announcement with no identified dependency."""
    if not unspecified_review_handoff(output):
        return None
    blockers = [tool for tool in request.tools if _tool_name(tool) == "report_agent_blocked"]
    if len(blockers) != 1:
        return None
    call = output.tool_calls[0]
    ack = ToolMessage(
        content="No coordination request was opened: this call did not identify a missing fact. "
        "If a specific answer from the coordinator is necessary, use report_agent_blocked with "
        "missing_fact and the question in message. Otherwise submit VerificationReport from "
        "the existing observations, including any unsupported items. No investigation tools "
        "are available during this handoff.",
        name=call["name"],
        tool_call_id=call["id"],
        additional_kwargs={"zeek_review_handoff": "not_dispatched"},
    )
    history: list[Any] = [*response.result, ack]
    return request.override(tools=blockers, messages=[*request.messages, *history]), history
