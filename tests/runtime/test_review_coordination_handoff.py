"""An ambiguous handoff from a formal reviewer must not checkpoint a nonexistent dependency."""

import pytest
from langchain.agents import create_agent
from langchain.agents.structured_output import AutoStrategy
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.runtime.test_report_auto_tools import AutomaticModel, report
from zeekagent.adapters.engines.langgraph.verification.verification_output import (
    VerificationOutputFormat,
)
from zeekagent.domain.verification import VerificationReport


def call(name, args, identifier):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": identifier}])


@pytest.mark.parametrize("needs_fact", [False, True])
async def test_managed_review_resolves_handoff_without_losing_evidence_or_genuine_questions(
    needs_fact,
):
    interrupts = []
    investigations = []

    def report_agent_blocked(message: str, missing_fact: str | None = None) -> str:
        """Ask the coordinator for a specific missing fact."""
        interrupts.append((message, missing_fact))
        return "The assigned entry file is app.js."

    def inspect_source(path: str) -> str:
        """Inspect an allowed file during investigation."""
        investigations.append(path)
        return "The evidence was already recorded."

    initial = call(
        "report_agent_blocked",
        {"message": "No unanswered coordinator question remains."},
        "initial",
    )
    confirmed = call(
        "report_agent_blocked",
        {
            "message": "Which of the two files is the live entry?",
            "missing_fact": "The actual runtime entry filename.",
        },
        "confirmed",
    )
    final = call("VerificationReport", report(), "completed")
    model = AutomaticModel(
        responses=[initial, *([confirmed] if needs_fact else []), final],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": True}},
    )
    output = VerificationOutputFormat(managed_review_handoff=True)
    result = await create_agent(
        model,
        tools=[inspect_source, report_agent_blocked],
        middleware=[output],
        response_format=AutoStrategy(VerificationReport),
    ).ainvoke(
        {
            "messages": [
                HumanMessage(content="Complete verification against the available evidence.")
            ]
        }
    )
    assert interrupts == (
        [(confirmed.tool_calls[0]["args"]["message"], "The actual runtime entry filename.")]
        if needs_fact
        else []
    )
    assert investigations == []
    assert result["structured_response"] == report()
    bound = model.bindings[1]["tools"]
    names = {t["function"]["name"] if isinstance(t, dict) else t.name for t in bound}
    assert names == {"VerificationReport", "report_agent_blocked"}
    acks = [
        m for m in result["messages"] if isinstance(m, ToolMessage) and m.tool_call_id == "initial"
    ]
    assert (
        len(acks) == 1 and acks[0].additional_kwargs.get("zeek_review_handoff") == "not_dispatched"
    )


async def test_unlisted_execution_call_during_review_handoff_is_never_dispatched():
    executed = []

    def report_agent_blocked(message: str, missing_fact: str | None = None) -> str:
        """Ask for a concrete dependency."""
        executed.append("interrupted")
        return "unexpected"

    def inspect_source(path: str) -> str:
        """Read an allowed file only during investigation."""
        executed.append(path)
        return "unexpected"

    blocked = {
        **report(),
        "status": "blocked",
        "user_answer": None,
        "summary": "No further execution occurred.",
    }
    model = AutomaticModel(
        responses=[
            call("report_agent_blocked", {"message": "Ready to deliver."}, "ambiguous"),
            call("inspect_source", {"path": "unneeded.txt"}, "unlisted"),
            call("VerificationReport", blocked, "closed"),
        ],
        profile={"tool_calling": True, "structured_output": False},
        metadata={"zeek_capabilities": {"native_schema": False, "forced_tools": True}},
    )
    result = await create_agent(
        model,
        tools=[report_agent_blocked, inspect_source],
        response_format=AutoStrategy(VerificationReport),
        middleware=[VerificationOutputFormat(managed_review_handoff=True)],
    ).ainvoke({"messages": [HumanMessage(content="Submit the established result.")]})
    assert executed == []
    assert result["structured_response"]["status"] == "blocked"
