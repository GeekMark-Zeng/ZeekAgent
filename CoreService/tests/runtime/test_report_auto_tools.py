"""Report-only tools work with automatic choice without acquiring execution authority."""

from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import AutoStrategy
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import Field

from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.verification_output import VerificationOutputFormat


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


async def test_auto_report_citation_repair_preserves_the_actual_findings():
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
                    ("VerificationReport", first),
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
