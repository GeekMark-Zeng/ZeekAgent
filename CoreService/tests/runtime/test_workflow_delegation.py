"""Workflow Agents delegate through native children with retained ancestor ceilings."""

import asyncio

import pytest
from langgraph.graph import END, START, StateGraph

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_workflow_agents import ResultState, prepare
from zeekagent.application.agents import AgentService
from zeekagent.configuration.agent_selection import bind_definition
from zeekagent.domain.agents import AgentPatch
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.workflow_resources import WorkflowDelegateBinding
from zeekagent.runtime.agent_policy import AgentPolicy
from zeekagent.runtime.delegation import Delegation


@pytest.mark.parametrize("capacity", [1, 2])
async def test_workflow_agent_delegates_with_independent_context_and_owned_history(
    execution, capacity
):
    runs, driver, *_ = execution
    run, config, agent, node, runner, _ = await prepare(
        execution, agent_name="deepbuild", tools=["delegate_task", "read_file"]
    )
    runner.capacity = runner.child_capacity = asyncio.Semaphore(capacity)
    candidates = await runner.parent.agent_policy.catalog.available(None)
    child = bind_definition(
        next(item for item in candidates if item.definition.name == "code-reviewer"), candidates
    )
    requests = []

    async def respond(payload):
        requests.append(payload)
        if not payload.get("response_format"):
            assert "CHILD_ONLY_TASK" in str(payload["messages"])
            assert "PARENT_ONLY_TOPIC" not in str(payload["messages"])
            assert "delegate_task" not in str(payload.get("tools", []))
            return chat_stream()
        if not any(item["role"] == "tool" for item in payload["messages"]):
            return tool_stream(
                [("delegate_task", {"agent": "code-reviewer", "task": "CHILD_ONLY_TASK"})]
            )
        assert "Hello" in str(payload["messages"])
        return json_stream({"output": {"text": "delegated"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node,
                agent,
                config.model_binding,
                [],
                {"topic": "PARENT_ONLY_TOPIC"},
                "node-task",
                delegates=[WorkflowDelegateBinding(agent=child)],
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
    assert result["result"] == {"text": "delegated"}
    records = await invocation_records(runs, run.id)
    node_record = next(
        item for item in records if item["kind"] == "subagent" and item["depth"] == 1
    )
    nested = next(item for item in records if item["depth"] == 2)
    assert nested["parent_id"] == node_record["id"]
    assert nested["summary"] == "Hello" and nested["status"] == "succeeded"
    assert len(requests) == 3


async def test_nested_workflow_delegate_retains_root_live_disable_and_node_tool_ceiling(execution):
    runs, driver, *_ = execution
    _, config, agent, node, runner, _ = await prepare(
        execution, agent_name="deepbuild", tools=["delegate_task", "read_file"]
    )
    candidates = await runner.parent.agent_policy.catalog.available(None)
    child = bind_definition(
        next(item for item in candidates if item.definition.name == "code-reviewer"), candidates
    )
    frozen = runner.node_configuration(
        node, agent, config.model_binding, [], delegates=[WorkflowDelegateBinding(agent=child)]
    )
    delegation = Delegation(driver, runner.parent, runner.scope)
    delegation.configuration = frozen
    selected = delegation.child_configuration(frozen.subagent_bindings[0], [])
    assert selected.ancestor_agent_bindings == [config.agent_binding]
    assert selected.tool_permissions["parent"]["allowed_tools"] == ["delegate_task", "read_file"]
    policy = AgentPolicy(runs.database, driver.settings, selected)
    assert (await policy.current_limit("read_file")).permission == "workspace_readonly"
    service = AgentService(runs.database, driver.settings)
    root = await service.get(config.agent_binding.id)
    await service.change(root.id, AgentPatch(enabled=False), root.version)
    with pytest.raises(ServiceError):
        await policy.current_limit("read_file")
