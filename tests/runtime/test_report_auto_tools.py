"""Report-only tools work with automatic choice without acquiring execution authority."""

from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain.agents.structured_output import AutoStrategy
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import Field

from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.domain.verification import VerificationReport


class AutomaticModel(FakeMessagesListChatModel):
    bindings: list[dict[str, Any]] = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        self.bindings.append({"tools": tools, **kwargs})
        return self.bind(tools=tools, **kwargs)


def report():
    return {
        "status": "passed",
        "summary": 'The actual text contains "quoted words"; its source matches the requirement.',
        "user_answer": "The requested source check passed.",
        "findings": [],
        "affected_paths": [],
        "dependency_paths": ["app.js"],
        "process_ids": [],
    }


@pytest.mark.parametrize("forced", [False, True])
async def test_complete_report_sent_to_blocker_is_consumed_without_coordination_or_regeneration(
    forced,
):
    dispatched = []

    def report_agent_blocked(message: str = "") -> str:
        """Ask for a missing fact, never complete a report."""
        dispatched.append(message)
        return "The report endpoint is available."

    original = AIMessage(
        content="",
        tool_calls=[{"name": "report_agent_blocked", "args": report(), "id": "misrouted"}],
    )
    model = AutomaticModel(
        responses=[
            original,
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "VerificationReport",
                        "args": report(),
                        "id": "regenerated",
                    }
                ],
            ),
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": forced}},
    )
    result = await create_agent(
        model,
        tools=[report_agent_blocked],
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat()],
    ).ainvoke({"messages": [HumanMessage(content="Return the complete observed report.")]})

    assert result["structured_response"] == report()
    assert len(model.bindings) == 1
    assert dispatched == []
    assert original.tool_calls[0]["name"] == "report_agent_blocked"
    acknowledgments = [item for item in result["messages"] if isinstance(item, ToolMessage)]
    assert len(acknowledgments) == 1
    assert acknowledgments[0].tool_call_id == "misrouted"
    assert acknowledgments[0].additional_kwargs["zeek_report_channel_recovery"] == {
        "original_tool_name": "report_agent_blocked",
        "report_name": "VerificationReport",
    }


async def test_real_missing_fact_request_still_reaches_coordinator():
    dispatched = []

    def report_agent_blocked(message: str) -> str:
        """Ask the coordinator for a missing fact."""
        dispatched.append(message)
        return "The required source is app.js."

    model = AutomaticModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "report_agent_blocked",
                        "args": {"message": "Which source is assigned?"},
                        "id": "question",
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "VerificationReport",
                        "args": report(),
                        "id": "report",
                    }
                ],
            ),
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    result = await create_agent(
        model,
        tools=[report_agent_blocked],
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat()],
    ).ainvoke({"messages": [HumanMessage(content="Inspect the assigned source.")]})
    assert dispatched == ["Which source is assigned?"]
    assert len(model.bindings) == 2
    assert result["structured_response"] == report()


@pytest.mark.parametrize("case", ["mixed", "ordinary", "ambiguous", "incomplete"])
async def test_report_channel_recovery_cannot_consume_execution_or_ambiguous_requests(case):
    arguments = report()
    name = "write_file" if case == "ordinary" else "report_agent_blocked"
    if case == "ambiguous":
        arguments["message"] = "The coordinator must resolve a missing fact."
    if case == "incomplete":
        del arguments["user_answer"]
    calls = [{"name": name, "args": arguments, "id": "original"}]
    if case == "mixed":
        calls.append({"name": "inspect_source", "args": {}, "id": "read"})
    original = AIMessage(content="", tool_calls=calls)
    response = ModelResponse(result=[original])

    async def handler(request):
        return response

    actual = await VerificationOutputFormat().awrap_model_call(
        ModelRequest(
            model=AutomaticModel(responses=[], profile={"tool_calling": True}),
            messages=[HumanMessage(content="Check the assigned source.")],
        ),
        handler,
    )
    assert actual.structured_response is None
    assert actual.result == [original]


@pytest.mark.parametrize("read_first", [False, True])
async def test_reasoning_model_can_deliver_typed_report_without_forcing_or_repeating_tools(
    read_first,
):
    reads = []

    def inspect_source() -> str:
        """Read the assigned source once."""
        reads.append("app.js")
        return 'The actual text contains "quoted words".'

    responses = (
        [AIMessage(content="", tool_calls=[{"name": "inspect_source", "args": {}, "id": "read"}])]
        if read_first
        else []
    )
    responses.append(
        AIMessage(
            content="",
            tool_calls=[{"name": "VerificationReport", "args": report(), "id": "report"}],
        )
    )
    model = AutomaticModel(
        responses=responses,
        profile={"tool_calling": True, "structured_output": False},
        metadata={
            "zeek_capabilities": {"native_schema": False, "forced_tools": False, "json_mode": False}
        },
    )
    result = await create_agent(
        model,
        tools=[inspect_source] if read_first else [],
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat()],
    ).ainvoke(
        {"messages": [HumanMessage(content="Check the source and report the observed result.")]}
    )
    assert result["structured_response"] == report()
    assert reads == (["app.js"] if read_first else [])
    assert len(model.bindings) == (2 if read_first else 1)
    for binding in model.bindings:
        names = [
            tool["function"]["name"] if isinstance(tool, dict) else tool.name
            for tool in binding["tools"]
        ]
        assert names.count("VerificationReport") == 1
        assert set(names) == (
            {"VerificationReport", "inspect_source"} if read_first else {"VerificationReport"}
        )
        assert binding["tool_choice"] == "auto"
        assert "response_format" not in binding
    assert (
        sum(
            message.type == "tool" and message.tool_call_id == "report"
            for message in result["messages"]
        )
        == 1
    )


@pytest.mark.parametrize("channel", ["PrimaryVerificationReport", "VerificationReport"])
async def test_projected_collection_keeps_the_matching_receipt_before_main_repair(channel):
    from langchain.agents.middleware import AgentMiddleware

    from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_state_update import (
        replace_model_context,
    )

    class CheckpointProjection(AgentMiddleware):
        async def awrap_model_call(self, request, handler):
            return replace_model_context(await handler(request), request.messages)

    original = {**report(), "status": "blocked", "user_answer": None}
    call = {"name": channel, "args": original, "id": "return-to-repair"}
    model = AutomaticModel(
        responses=[AIMessage(content="", tool_calls=[call])],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    fmt = VerificationOutputFormat(report_name=channel)
    result = await create_agent(
        model,
        tools=[],
        response_format=AutoStrategy(fmt.schema),
        middleware=[fmt, CheckpointProjection()],
    ).ainvoke(
        {"messages": [HumanMessage(content="Collect the current verification result.")]},
        config={"recursion_limit": 6},
    )
    assert result["structured_response"]["status"] == "blocked"
    assert len(model.bindings) == 1
    history = result["messages"]
    assert [m.tool_call_id for m in history if isinstance(m, ToolMessage)] == [call["id"]]
    assert history[-1].name == channel
    assert history[-2].tool_calls[0]["id"] == call["id"]


async def test_auto_report_format_repair_cannot_invent_pass_or_repeat_execution_tools():
    reads = []

    def inspect_source() -> str:
        """Inspect the assigned source."""
        reads.append("read")
        return "source"

    model = AutomaticModel(
        responses=[
            AIMessage(content="Review finished; no structured outcome was supplied."),
            AIMessage(
                content="",
                tool_calls=[{"name": "VerificationReport", "args": report(), "id": "report"}],
            ),
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    result = await create_agent(
        model,
        tools=[inspect_source],
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat()],
    ).ainvoke({"messages": [HumanMessage(content="Report the observed source check.")]})
    assert len(model.bindings) == 2 and reads == []
    assert [item["function"]["name"] for item in model.bindings[1]["tools"]] == [
        "VerificationReport"
    ]
    assert result["structured_response"]["status"] == "blocked"
    assert "original outcome" in result["structured_response"]["summary"]


@pytest.mark.parametrize("completion_name", ["VerificationReport", "report_agent_blocked"])
async def test_auto_report_citation_repair_preserves_the_actual_findings(completion_name):
    from copy import deepcopy

    failed = {
        **report(),
        "status": "failed",
        "findings": ["The label contradicts the observed state."],
    }
    first = {**failed, "process_ids": ["process-typo"]}
    final = {**failed, "process_ids": ["process-observed"]}
    patch = {
        "replacements": [{"unavailable_id": "process-typo", "process_ids": ["process-observed"]}]
    }
    calls = []

    async def available(identifiers, passing=False):
        calls.append(identifiers)
        return identifiers & {"process-observed"}

    model = AutomaticModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": name, "args": deepcopy(value), "id": f"report-{index}"}],
            )
            for index, (name, value) in enumerate(
                [
                    (completion_name, first),
                    ("ReceiptCitationPatch", patch),
                ]
            )
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": False}},
    )
    result = await create_agent(
        model,
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat(receipt_lookup=available)],
    ).ainvoke(
        {"messages": [HumanMessage(content="Report the observed defect without rerunning it.")]}
    )
    assert result["structured_response"] == final
    assert len(model.bindings) == 2 and len(calls) == 2
    assert all(len(binding["tools"]) == 1 for binding in model.bindings)
