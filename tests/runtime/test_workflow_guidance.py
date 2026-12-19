"""Workflow guidance supersedes pending proposals without replaying completed nodes."""

import pytest
from langgraph.graph import END, START, StateGraph

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_workflow_agents import ResultState, prepare
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.domain.runs import RunInputCreate


@pytest.mark.parametrize("proposal", ["output", "tool"])
async def test_guidance_during_workflow_model_reconsiders_output_in_same_generation(
    execution, proposal
):
    runs, driver, *_ = execution
    run, config, agent, node, runner, _ = await prepare(execution, tools=["read_file"])
    requests = []

    async def respond(payload):
        if "task_constraint" in str(payload.get("response_format", {})):
            return json_stream(decision("question"))
        requests.append(payload)
        if len(requests) == 1:
            current = await runs.get(run.id)
            await driver.inputs.submit(
                run.id,
                RunInputCreate.model_validate(
                    {
                        "kind": "steer",
                        "expected_generation": current.generation,
                        "input": {
                            "content_blocks": [{"type": "text", "text": "USE REVISED TOPIC"}]
                        },
                    }
                ),
                current.version,
                "workflow-guidance",
            )
            return (
                tool_stream([("read_file", {"path": "obsolete.txt"})])
                if proposal == "tool"
                else json_stream({"output": {"text": "obsolete"}})
            )
        assert "USE REVISED TOPIC" in str(payload["messages"])
        assert "obsolete" not in str(payload["messages"])
        return json_stream({"output": {"text": "revised"}})

    transport(execution, respond)
    completed_nodes = []

    async def first(state):
        completed_nodes.append("first")
        return {}

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node, agent, config.model_binding, [], {"topic": "original"}, "native-task"
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("first", first)
        .add_node("agent", execute)
        .add_edge(START, "first")
        .add_edge("first", "agent")
        .add_edge("agent", END)
        .compile(checkpointer=driver.connections.saver)
    )
    result = await graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}})
    assert result["result"] == {"text": "revised"}
    assert len(requests) == 2
    assert completed_nodes == ["first"]
    current = await runs.get(run.id)
    assert current.generation == run.generation
    assert current.pending_input_ids == []
    async with runs.database.engine.connect() as connection:
        history = (await connection.scalars(message_view(run.session_id))).all()
    assert not any(item["role"] == "tool" for item in history)
    guidance = next(item for item in history if item["role"] == "user" and item["source_ids"])
    revised = next(
        item
        for item in history
        if item["role"] == "assistant" and guidance["id"] in item["source_ids"]
    )
    assert "revised" in str(revised["content_blocks"])


async def test_guidance_at_tool_dispatch_returns_error_without_executing_stale_read(
    execution, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.agent.internal.tools import file_tools as file_tools

    runs, driver, *_ = execution
    run, config, agent, node, runner, _ = await prepare(execution, tools=["read_file"])
    original = file_tools.guard_proposal
    injected = False
    requests = []

    async def guard(database, owner, source_message_id, *, apply_pending=True):
        nonlocal injected
        if not injected:
            injected = True
            current = await runs.get(owner.id)
            await driver.inputs.submit(
                owner.id,
                RunInputCreate.model_validate(
                    {
                        "kind": "steer",
                        "expected_generation": current.generation,
                        "input": {"content_blocks": [{"type": "text", "text": "DO NOT READ"}]},
                    }
                ),
                current.version,
                "late-guidance",
            )
        await original(database, owner, source_message_id, apply_pending=apply_pending)

    monkeypatch.setattr(file_tools, "guard_proposal", guard)

    async def respond(payload):
        if "task_constraint" in str(payload.get("response_format", {})):
            return json_stream(decision("question"))
        requests.append(payload)
        if len(requests) == 1:
            return tool_stream([("read_file", {"path": "private.txt"})])
        assert "DO NOT READ" in str(payload["messages"])
        assert "superseded this proposal" in str(payload["messages"])
        return json_stream({"output": {"text": "respected"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node, agent, config.model_binding, [], {"topic": "read"}, "late-task"
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("agent", execute)
        .add_edge(START, "agent")
        .add_edge("agent", END)
        .compile(checkpointer=driver.connections.saver)
    )
    result = await graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}})
    assert result["result"] == {"text": "respected"}
    assert len(requests) == 2
    async with runs.database.engine.connect() as connection:
        tools = (await connection.scalars(message_view(run.session_id, role="tool"))).all()
    assert len(tools) == 1
    assert tools[0]["content_blocks"][0]["data"]["status"] == "error"
    assert tools[0]["content_blocks"][0]["data"]["operation_id"] is None
