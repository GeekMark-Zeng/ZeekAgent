"""Verify native parallel specialist namespaces and interrupt continuation."""

import operator
from typing import Annotated, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, StateSnapshot, interrupt

pytestmark = pytest.mark.compatibility


class SpecialistState(TypedDict):
    invocation_id: str
    results: list[str]


class DispatchState(TypedDict):
    tasks: list[str]
    results: Annotated[list[str], operator.add]


async def test_send_specialists_keep_independent_checkpoints_and_resume_only_once():
    effects = []

    async def work(state: SpecialistState):
        answer = interrupt({"invocation_id": state["invocation_id"]})
        effects.append(state["invocation_id"])
        return {"results": [state["invocation_id"] + ":" + answer]}

    child = StateGraph(SpecialistState)
    child.add_node("work", work)
    child.add_edge(START, "work")
    child.add_edge("work", END)
    parent = StateGraph(DispatchState)
    parent.add_node("specialist", child.compile())
    parent.add_conditional_edges(
        START,
        lambda state: [
            Send("specialist", {"invocation_id": task, "results": []}) for task in state["tasks"]
        ],
    )
    parent.add_edge("specialist", END)
    saver = InMemorySaver()
    graph = parent.compile(checkpointer=saver)
    config = {"configurable": {"thread_id": "parallel-specialists"}}
    paused = await graph.ainvoke({"tasks": ["review", "research"], "results": []}, config)
    assert effects == []
    assert len(paused["__interrupt__"]) == 2
    snapshot = await graph.aget_state(config, subgraphs=True)
    nested = [task.state for task in snapshot.tasks]
    assert all(isinstance(state, StateSnapshot) for state in nested)
    namespaces = {state.config["configurable"]["checkpoint_ns"] for state in nested}
    assert len(namespaces) == 2
    saved = [item async for item in saver.alist(config)]
    assert {item.checkpoint["channel_values"].get("invocation_id") for item in saved} >= {
        "review",
        "research",
    }
    answers = {item.id: "accepted" for item in paused["__interrupt__"]}
    completed = await graph.ainvoke(Command(resume=answers), config)
    assert sorted(completed["results"]) == ["research:accepted", "review:accepted"]
    assert sorted(effects) == ["research", "review"]
    assert not (await graph.aget_state(config, subgraphs=True)).interrupts
