"""Historical commands may change business ownership without rewriting checkpoint history."""

import operator
from typing import Annotated, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class ReplayState(TypedDict):
    run_id: str
    observations: Annotated[list[str], operator.add]


@pytest.mark.parametrize("parallel", [False, True])
async def test_historical_command_reexecutes_only_following_nodes_with_new_owner(parallel):
    calls = []

    def node(name):
        async def observe(state):
            value = name + ":" + state["run_id"]
            calls.append(value)
            return {"observations": [value]}

        return observe

    builder = StateGraph(ReplayState)
    builder.add_node("first", node("first"))
    builder.add_node("left", node("left"))
    builder.add_edge(START, "first")
    builder.add_edge("first", "left")
    builder.add_edge("left", END)
    if parallel:
        builder.add_node("right", node("right"))
        builder.add_edge("first", "right")
        builder.add_edge("right", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "original-thread"}}
    await graph.ainvoke({"run_id": "original", "observations": []}, config)
    original = await graph.aget_state(config)
    history = [state async for state in graph.aget_state_history(config)]
    point = next(state for state in history if "left" in state.next)
    calls.clear()
    result = await graph.ainvoke(Command(update={"run_id": "replay"}), point.config)
    assert set(calls) == ({"left:replay", "right:replay"} if parallel else {"left:replay"})
    assert result["observations"][0] == "first:original"
    assert "left:original" not in result["observations"]
    assert (await graph.aget_state(original.config)).values["run_id"] == "original"
    latest = await graph.aget_state(config)
    assert latest.values["run_id"] == "replay"
    assert latest.config["configurable"]["thread_id"] == "original-thread"


async def test_replay_reenters_a_nested_interrupt_with_new_business_identity():
    async def question(state):
        answer = interrupt({"owner": state["run_id"]})
        return {"observations": [state["run_id"] + ":" + answer]}

    child_builder = StateGraph(ReplayState)
    child_builder.add_node("question", question)
    child_builder.add_edge(START, "question")
    child_builder.add_edge("question", END)
    parent_builder = StateGraph(ReplayState)
    parent_builder.add_node("child", child_builder.compile())
    parent_builder.add_edge(START, "child")
    parent_builder.add_edge("child", END)
    parent = parent_builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "nested-original"}}
    result = await parent.ainvoke({"run_id": "original", "observations": []}, config)
    assert result["__interrupt__"][0].value == {"owner": "original"}
    paused = await parent.aget_state(config)
    await parent.ainvoke(Command(resume="original-answer"), config)
    original = await parent.aget_state(config)
    replayed = await parent.ainvoke(Command(update={"run_id": "replay"}), paused.config)
    assert replayed["__interrupt__"][0].value == {"owner": "replay"}
    assert "original:original-answer" not in replayed["observations"]
    assert (await parent.aget_state(original.config)).values["observations"] == [
        "original:original-answer"
    ]
