"""Workflow main-agent nodes use generic durable tasks with frozen ancestor limits."""

import asyncio
import json

import pytest
from langgraph.graph import END, START, StateGraph

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_workflow_agents import ResultState, prepare
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)


@pytest.mark.parametrize("capacity", [1, 2])
async def test_workflow_main_delegates_without_builtin_subagents_or_capacity_deadlock(
    execution, capacity
):
    runs, driver, *_ = execution
    run, config, agent, node, runner, _ = await prepare(
        execution,
        agent_name="zeekagent",
        tools=[
            "start_agent_task",
            "reply_agent_task",
            "get_agent_tasks",
            "wait_agent_tasks",
            "read_file",
        ],
    )
    runner.capacity = runner.child_capacity = asyncio.Semaphore(capacity)
    repository = AgentTaskRepository(runs.database, config.development_id)
    calls = 0

    async def respond(payload):
        nonlocal calls
        if "Complete this one admitted assignment" in json.dumps(payload["messages"][0]):
            assert "CHILD_ONLY_TASK" in str(payload["messages"])
            assert "PARENT_ONLY_TOPIC" not in str(payload["messages"])
            assert "start_agent_task" not in str(payload.get("tools", []))
            return chat_stream()
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "title": "Inspect the supplied topic",
                            "purpose": "analysis",
                            "task": "CHILD_ONLY_TASK",
                            "acceptance_criteria": ["Return a supported result."],
                        },
                    )
                ]
            )
        if calls == 2:
            tasks = driver.task_scheduler.entries[run.id]
            cursor = 0
            while True:
                task = (await repository.list())[0]
                if task.status not in {"queued", "running"}:
                    break
                cursor = (await tasks.coordinator.wait(cursor, 5))["cursor"]
            assert task.status == "succeeded", task.result
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        return json_stream({"output": {"text": "delegated"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node, agent, config.model_binding, [], {"topic": "PARENT_ONLY_TOPIC"}, "node-task"
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("agent", execute)
        .add_edge(START, "agent")
        .add_edge("agent", END)
        .compile(checkpointer=driver.connections.saver)
    )
    result = await asyncio.wait_for(
        graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}}), 25
    )
    assert result["result"] == {"text": "delegated"}
    records = await invocation_records(runs, run.id)
    nested = next(item for item in records if item["depth"] == 2)
    task = (await repository.list())[0]
    assert task.status == "accepted" and task.invocation_id == nested["id"]
    assert nested["task_id"] == task.id and nested["title"] == "Inspect the supplied topic"
    assert task.execution_binding["parent"]["id"] == agent.id
    assert task.execution_binding["ancestors"] == [config.agent_binding.model_dump(mode="json")]
