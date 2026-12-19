"""Verification scheduling must not cap productive agent execution or discard its progress."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError

from tests.runtime.test_repair_coordination import ObservedModel, runner_graph
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.failure_diagnostics import (
    execution_failure_diagnostic,
)


async def test_repair_agent_has_an_independent_budget_under_a_small_scheduler_budget():
    effects = []

    async def write_file(index: int) -> str:
        """Save the next distinct part of the repair."""
        effects.append(index)
        return f"Saved part {index}."

    model = ObservedModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "write_file", "args": {"index": index}, "id": str(index)}],
            )
            for index in range(40)
        ]
        + [AIMessage(content="Repair complete.")],
        max_calls=41,
    )
    graph = runner_graph(model, None, [StructuredTool.from_function(coroutine=write_file)])
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="Complete the scoped repair.")], "reports": {}},
        {"configurable": {"thread_id": "independent-repair-budget"}, "recursion_limit": 100},
    )
    assert not result.get("__interrupt__")
    assert result["messages"][-1].content == "Repair complete."
    assert effects == list(range(40))
    assert len(model.calls) == 41


def test_native_step_limit_has_a_specific_sanitized_recovery_diagnostic():
    diagnostic = execution_failure_diagnostic(GraphRecursionError("private graph state"))
    assert diagnostic.code == "graph_step_budget_exhausted"
    assert diagnostic.details["reason"] == "graph_step_budget_exhausted"
    assert diagnostic.details["resume_required"] is True
    assert "checkpoint" in diagnostic.message.lower()
    assert "private graph state" not in diagnostic.model_dump_json()


async def test_legacy_nested_step_failure_resumes_with_the_same_completed_effects(monkeypatch):
    import zeekagent.adapters.engines.langgraph.verification.repair as repair

    effects = []

    async def write_file(index: int) -> str:
        """Save the next distinct repair effect."""
        effects.append(index)
        return f"Saved part {index}."

    model = ObservedModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "write_file", "args": {"index": index}, "id": str(index)}],
            )
            for index in range(40)
        ]
        + [AIMessage(content="Completed after recovery.")],
        max_calls=41,
    )
    graph = runner_graph(model, None, [StructuredTool.from_function(coroutine=write_file)])
    config = {"configurable": {"thread_id": "legacy-repair-budget"}, "recursion_limit": 100}

    async def legacy_invoke(graph, value, config=None):
        return await graph.ainvoke(value, config)

    with monkeypatch.context() as legacy:
        legacy.setattr(repair, "invoke_agent", legacy_invoke)
        with pytest.raises(GraphRecursionError):
            await graph.ainvoke(
                {"messages": [HumanMessage(content="Finish the original repair.")], "reports": {}},
                config,
            )
    completed_before_resume = list(effects)
    assert 0 < len(effects) < 40
    result = await graph.ainvoke(None, config)
    assert result["messages"][-1].content == "Completed after recovery."
    assert effects == list(range(40))
    assert effects[: len(completed_before_resume)] == completed_before_resume
    assert len(model.calls) == 41
