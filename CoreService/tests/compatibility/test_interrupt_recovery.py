"""Parallel native questions only advertise the answers that are still pending."""

from typing import TypedDict

import pytest
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

pytestmark = pytest.mark.compatibility


class AnswerState(TypedDict):
    left: str
    right: str


async def test_answered_parallel_interrupt_is_not_pending_after_database_reopen(tmp_path):
    completed = []

    def question(name):
        def ask(state):
            answer = interrupt({"kind": "question", "question_id": name})
            completed.append(name)
            return {name: answer}

        return ask

    builder = StateGraph(AnswerState)
    for name in ("left", "right"):
        builder.add_node(name, question(name))
        builder.add_edge(START, name)
        builder.add_edge(name, END)
    config = {"configurable": {"thread_id": "answered-interrupt"}}
    database = str(tmp_path / "interrupt.db")
    async with AsyncSqliteSaver.from_conn_string(database) as saver:
        graph = builder.compile(checkpointer=saver)
        result = await graph.ainvoke({"left": "", "right": ""}, config)
        identifiers = {item.value["question_id"]: item.id for item in result["__interrupt__"]}
        await graph.ainvoke(Command(resume={identifiers["left"]: "Use SQLite"}), config)

    async with AsyncSqliteSaver.from_conn_string(database) as saver:
        graph = builder.compile(checkpointer=saver)
        pending = (await graph.aget_state(config)).interrupts
        assert [item.id for item in pending] == [identifiers["right"]]
        result = await graph.ainvoke(Command(resume={identifiers["right"]: "Build it"}), config)
        assert result == {"left": "Use SQLite", "right": "Build it"}
        assert completed == ["left", "right"]
        assert (await graph.aget_state(config)).next == ()
