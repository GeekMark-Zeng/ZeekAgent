"""Verify chat, harmless tool continuation, and schema validation through managed models."""

from dataclasses import dataclass
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.structured_output import AutoStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    reported_usage,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredOutputFormat,
)
from zeekagent.adapters.storage.api.usage import aggregate_usage
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.runs import Usage
from zeekagent.ports.api.threads import joined_thread


class ProbeReply(StrictModel):
    status: Literal["ok"]


@dataclass(frozen=True)
class CapabilityProbe:
    diagnostics: list[Diagnostic]
    usage: Usage


async def probe_capabilities(model: BaseChatModel) -> CapabilityProbe:
    diagnostics = []
    usage = []
    response = await model.ainvoke([HumanMessage(content="Reply with OK.")])
    if not isinstance(response, AIMessage) or not response.text:
        raise ServiceError(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED, "The chat probe returned no text.", 422
        )
    usage.append(reported_usage(response))
    diagnostics.append(
        Diagnostic(code="provider_chat_verified", message="Text output verified.", severity="info")
    )
    if (model.profile or {}).get("tool_calling") is True:
        tool = {
            "type": "function",
            "function": {
                "name": "provider_capability_probe",
                "description": "Return the local constant OK; this probe has no external effects.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        }
        prompt = HumanMessage(
            content="Call provider_capability_probe exactly once with no arguments."
        )
        called = await model.bind_tools([tool], tool_choice="auto").ainvoke([prompt])
        if (
            not isinstance(called, AIMessage)
            or len(called.tool_calls) != 1
            or called.tool_calls[0]["name"] != "provider_capability_probe"
            or called.tool_calls[0]["args"] != {}
        ):
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "Chat succeeded, but the model did not return the declared harmless tool call.",
                422,
                details={"stage": "tool_call"},
            )
        usage.append(reported_usage(called))
        continued = await model.ainvoke(
            [
                prompt,
                called,
                ToolMessage(content="OK", tool_call_id=called.tool_calls[0]["id"]),
                HumanMessage(
                    content="The probe is complete. Reply with OK without further tool calls."
                ),
            ]
        )
        if not isinstance(continued, AIMessage) or not continued.text or continued.tool_calls:
            raise ServiceError(
                ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
                "The model could not continue after the harmless tool result.",
                422,
                details={"stage": "tool_continuation"},
            )
        usage.append(reported_usage(continued))
        diagnostics.append(
            Diagnostic(
                code="provider_tool_continuation_verified",
                message=(
                    "Tool calling and continuation verified with the original assistant message."
                ),
                severity="info",
            )
        )
    graph = await joined_thread(
        create_agent,
        model,
        response_format=AutoStrategy(ProbeReply.model_json_schema()),
        middleware=[StructuredOutputFormat(ProbeReply)],
    )
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content='Return JSON with status equal to "ok".')]},
        config={"recursion_limit": 8},
    )
    ProbeReply.model_validate(result.get("structured_response"))
    usage.extend(
        reported_usage(message) for message in result["messages"] if isinstance(message, AIMessage)
    )
    diagnostics.append(
        Diagnostic(
            code="provider_structure_verified",
            message="The configured structured-output strategy passed local schema validation.",
            severity="info",
        )
    )
    return CapabilityProbe(diagnostics, aggregate_usage(usage))
