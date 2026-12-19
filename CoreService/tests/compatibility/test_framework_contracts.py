"""Executable contracts for the pinned beta APIs and shared SQLite components."""

from pathlib import Path

import pytest
from fastmcp import FastMCP
from jsonlogic import JSONLogicExpression
from jsonlogic.evaluation import evaluate
from jsonlogic.operators import operator_registry
from jsonlogic.registry import OperatorRegistry, UnknownOperator
from langchain.agents import create_agent
from langchain.mcp import MCPAdapter
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.store.sqlite import AsyncSqliteStore
from langgraph.types import Command, interrupt

from zeekagent.modules.agent.internal.engines.langgraph.graph_stream import stream_graph

pytestmark = pytest.mark.compatibility


async def test_nested_agent_stream_and_store_survive_shared_database_reopen(tmp_path: Path):
    database = str(tmp_path / "shared.db")
    config = {"configurable": {"thread_id": "compatibility-thread"}}
    model = FakeMessagesListChatModel(responses=[AIMessage(content="Pinned agent completed.")])
    builder = StateGraph(MessagesState)
    builder.add_node("agent", create_agent(model))
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)

    async with (
        AsyncSqliteSaver.from_conn_string(database) as saver,
        AsyncSqliteStore.from_conn_string(database) as store,
    ):
        await store.setup()
        await store.aput(("users", "local", "memories"), "fact", {"content": "Retained fact"})
        graph = builder.compile(checkpointer=saver, store=store)
        events = []

        async def record(event):
            events.append(event)

        output = await stream_graph(
            graph,
            {"messages": [HumanMessage(content="Run the compatibility contract.")]},
            config,
            consume=record,
        )
        assert output["messages"][-1].content == "Pinned agent completed."
        assert any(event["method"] == "messages" for event in events)
        assert any(event["params"]["namespace"] for event in events)
        assert [event["seq"] for event in events] == sorted({event["seq"] for event in events})

    async with (
        AsyncSqliteSaver.from_conn_string(database) as saver,
        AsyncSqliteStore.from_conn_string(database) as store,
    ):
        await store.setup()
        restored = await builder.compile(checkpointer=saver, store=store).aget_state(config)
        assert restored.values["messages"][-1].content == "Pinned agent completed."
        fact = await store.aget(("users", "local", "memories"), "fact")
        assert fact is not None and fact.value == {"content": "Retained fact"}


async def test_native_interrupt_resumes_from_sqlite_after_connections_reopen(tmp_path: Path):
    database = str(tmp_path / "interrupt.db")
    config = {"configurable": {"thread_id": "approval-thread"}}

    def approve(state: MessagesState):
        answer = interrupt({"kind": "approval", "action": "compatibility"})
        return {"messages": [AIMessage(content=answer)]}

    builder = StateGraph(MessagesState)
    builder.add_node("approve", approve)
    builder.add_edge(START, "approve")
    builder.add_edge("approve", END)
    async with AsyncSqliteSaver.from_conn_string(database) as saver:
        result = await builder.compile(checkpointer=saver).ainvoke(
            {"messages": [HumanMessage(content="Request approval.")]}, config
        )
        assert len(result["__interrupt__"]) == 1

    async with AsyncSqliteSaver.from_conn_string(database) as saver:
        graph = builder.compile(checkpointer=saver)
        result = await graph.ainvoke(Command(resume="Approved."), config)
        assert [message.content for message in result["messages"]] == [
            "Request approval.",
            "Approved.",
        ]
        assert (await graph.aget_state(config)).next == ()


async def test_new_mcp_adapter_discovers_and_calls_an_in_process_tool():
    server = FastMCP("Zeek compatibility")

    @server.tool
    def add(left: int, right: int) -> dict[str, int]:
        """Add two integers."""
        return {"total": left + right}

    async with MCPAdapter(server) as adapter:
        tools = await adapter.list_tools()
        tool = next(tool for tool in tools if tool.name == "add")
        result = await tool.ainvoke(
            {"name": "add", "args": {"left": 2, "right": 5}, "id": "call_1", "type": "tool_call"}
        )
        assert result.status == "success"
        assert '"total":7' in str(result.content).replace(" ", "")


def test_jsonlogic_registry_can_restrict_the_operator_set():
    registry = OperatorRegistry()
    for name in ("var", ">="):
        registry.register(name, operator_registry.get(name))
    expression = JSONLogicExpression.from_json({">=": [{"var": "/count"}, 2]})
    operator = expression.as_operator_tree(registry)
    assert evaluate(operator, {"count": 3}, data_schema=None) is True
    assert evaluate(operator, {"count": 1}, data_schema=None) is False
    with pytest.raises(UnknownOperator):
        JSONLogicExpression.from_json({"map": [[1, 2], {"var": ""}]}).as_operator_tree(registry)
