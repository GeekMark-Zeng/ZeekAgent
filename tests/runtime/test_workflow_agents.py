"""Workflow Agent nodes use native models, structured outputs, and live parent permissions."""

import asyncio
from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from tests.runtime.test_delegation import invocation_records, transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.structured_output import (
    StructuredResultSchema,
)
from zeekagent.adapters.engines.langgraph.workflows.workflow_agents import WorkflowAgentRunner
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_selection import (
    bind_definition,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.runtime import (
    RunConfigurationResolver,
)
from zeekagent.domain.agents import AgentCreate, AgentPatch
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import AgentNode
from zeekagent.workflows.workflow_values import WorkflowNodeFailure


class ResultState(TypedDict):
    result: dict


async def prepare(execution, *, tools=None, agent_name="code-reviewer"):
    runs, driver, session, *_ = execution
    resolver = RunConfigurationResolver(runs.database, driver.settings)
    original = runs.prepare_configuration

    async def standalone_configuration(session, request):
        return (await resolver.prepare(session, request, conversation=False)).model_copy(
            update={"task_scope_required": bool(tools and "start_agent_task" in tools)}
        )

    runs.prepare_configuration = standalone_configuration
    try:
        await accept(
            runs,
            session,
        )
    finally:
        runs.prepare_configuration = original
    run = await runs.claim("workflow-agent")
    config = await runs.configuration(run.id)
    invocation = await driver.journal.begin_invocation(
        run.id, run.generation, "workflow-root", kind="workflow"
    )
    attempt = await driver.journal.begin_attempt(invocation.id, "workflow-graph", kind="graph")
    observer = ModelObserver(driver.journal, invocation.id, parent_attempt_id=attempt.id)
    parent = FileToolMiddleware(
        run,
        config,
        driver.settings,
        observer,
        GraphEventProjection(observer),
        driver.processes,
        driver.credentials,
    )
    await parent.prepare()
    if agent_name in {"code-reviewer", "tester", "researcher", "architect", "developer", "devops"}:
        await AgentService(runs.database, driver.settings).create(
            AgentCreate.model_validate(
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": agent_name,
                        "type": "sub",
                        "description": "Focused workflow fixture template.",
                        "system_prompt": "Return the requested supported workflow result.",
                        "permission": "workspace_readonly",
                        "tools": [
                            "read_file",
                            "list_directory",
                            "search_files",
                            "search_content",
                            "git_status",
                            "git_diff",
                            "read_artifact",
                            "use_skill",
                            "ask_user",
                            "run_validation",
                        ],
                    },
                }
            ),
            "workflow-fixture-agent",
        )
    candidates = await AgentPolicy(runs.database, driver.settings, config).catalog.available(None)
    selected = bind_definition(
        next(item for item in candidates if item.definition.name == agent_name), candidates
    )
    node = AgentNode.model_validate(
        {
            "type": "agent",
            "agent_ref": selected.id,
            "model_ref": None,
            "input_schema": {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
            },
            "output_schema": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            "bindings": {"topic": {"from": "/input/topic"}},
            "tools": tools or [],
            "prompt": "Return a concise workflow result.",
        }
    )
    checks = []

    async def authorize():
        checks.append(True)
        await AgentPolicy(runs.database, driver.settings, config).current_limit()

    runner = WorkflowAgentRunner(
        driver, parent, ModelCallScope(), authorize, asyncio.Semaphore(2), node.output_schema
    )
    return run, config, selected, node, runner, checks


async def test_workflow_agent_runs_native_structured_model_and_records_independent_invocation(
    execution,
):
    run, config, agent, node, runner, checks = await prepare(execution)

    async def respond(payload):
        assert payload["response_format"]["json_schema"]["name"] == "WorkflowOutput"
        assert "WORKFLOW_TOPIC" in str(payload["messages"])
        return json_stream({"output": {"text": "Workflow result"}})

    transport(execution, respond)

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node, agent, config.model_binding, [], {"topic": "WORKFLOW_TOPIC"}, "native-task"
            )
        }

    graph = (
        StateGraph(ResultState)
        .add_node("agent", execute)
        .add_edge(START, "agent")
        .add_edge("agent", END)
        .compile(checkpointer=execution[1].connections.saver)
    )
    result = await graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}})
    assert result["result"] == {"text": "Workflow result"}
    assert len(checks) >= 2
    records = await invocation_records(execution[0], run.id)
    child = next(item for item in records if item["kind"] == "subagent")
    assert child["status"] == "succeeded"
    assert child["structured_result"] == {"output": {"text": "Workflow result"}}


async def test_workflow_agent_configuration_intersects_parent_and_node_tool_limits(execution):
    _, config, agent, node, runner, _ = await prepare(execution, tools=["read_file"])
    frozen = runner.node_configuration(node, agent, config.model_binding, [])
    assert frozen.workflow_parent is True
    assert frozen.parent_agent_binding == config.agent_binding
    assert frozen.tool_permissions["agent"]["allowed_tools"] == ["read_file"]
    assert frozen.tool_permissions["parent"] == config.tool_permissions["agent"]
    limit = await AgentPolicy(execution[0].database, execution[1].settings, frozen).current_limit(
        "read_file"
    )
    assert limit.permission == "workspace_readonly"


def test_json_structured_output_schema_preserves_types_and_freezes_input():
    schema = {
        "title": "WorkflowOutput",
        "type": "object",
        "properties": {"output": {"type": "integer"}},
        "required": ["output"],
        "additionalProperties": False,
    }
    compiled = StructuredResultSchema(schema)
    schema["properties"]["output"] = {"type": "string"}
    assert compiled.validate({"output": 1}) == {"output": 1}
    with pytest.raises(ServiceError) as error:
        compiled.validate({"output": True})
    assert error.value.code == ErrorCode.MODEL_CAPABILITY_UNSUPPORTED


async def test_invalid_native_structured_output_is_a_known_workflow_node_failure(execution):
    _, config, agent, node, runner, _ = await prepare(execution)

    async def respond(payload):
        return json_stream({"output": {"text": 123}})

    transport(execution, respond)
    with pytest.raises(WorkflowNodeFailure):
        await runner.execute_node(
            node, agent, config.model_binding, [], {"topic": "topic"}, "bad-output"
        )


async def test_policy_snapshot_cannot_offer_a_tool_excluded_by_the_workflow_node(execution):
    _, config, agent, node, runner, _ = await prepare(execution, tools=["read_file"])
    assert "list_directory" in agent.definition.tools
    frozen = runner.node_configuration(node, agent, config.model_binding, [])
    policy = AgentPolicy(execution[0].database, execution[1].settings, frozen)
    limit = await policy.current_limit()
    assert limit.allowed_tools == ["read_file"]
    with pytest.raises(ServiceError) as denied:
        await policy.current_limit("list_directory")
    assert denied.value.code == ErrorCode.PERMISSION_DENIED


async def test_live_parent_revocation_blocks_workflow_node_tool_dispatch(execution):
    _, config, agent, node, runner, _ = await prepare(execution, tools=["read_file"])
    frozen = runner.node_configuration(node, agent, config.model_binding, [])
    policy = AgentPolicy(execution[0].database, execution[1].settings, frozen)
    assert "read_file" in (await policy.current_limit("read_file")).allowed_tools
    service = AgentService(execution[0].database, execution[1].settings)
    parent = await service.get(config.agent_binding.id)
    await service.change(parent.id, AgentPatch(enabled=False), parent.version)
    with pytest.raises(ServiceError) as error:
        await policy.current_limit("read_file")
    assert error.value.code == ErrorCode.PERMISSION_DENIED


async def test_inherited_workflow_model_keeps_parent_fallbacks(execution):
    _, config, agent, node, runner, _ = await prepare(execution)
    fallback = config.model_binding.model_copy(update={"model_ref": "fallback/model"})
    runner.configuration.fallback_bindings.append(fallback)
    inherited = runner.node_configuration(node, agent, config.model_binding, [])
    assert inherited.fallback_bindings == [fallback]
    explicit = runner.node_configuration(node, agent, config.model_binding, [], [])
    assert explicit.fallback_bindings == []


async def test_workflow_review_exception_keeps_delegation_hidden_and_checks_ancestors(execution):
    _, config, agent, node, runner, _ = await prepare(
        execution, tools=["read_file"], agent_name="zeekagent"
    )
    frozen = runner.node_configuration(node, agent, config.model_binding, [])
    policy = AgentPolicy(execution[0].database, execution[1].settings, frozen)
    assert (await policy.parent_for_task(service_verification=True)).allowed_tools == ["read_file"]
    with pytest.raises(ServiceError) as hidden:
        await policy.parent_for_task(service_verification=False)
    assert hidden.value.code == ErrorCode.PERMISSION_DENIED

    restricted = frozen.model_copy(deep=True)
    restricted.tool_permissions["ancestors"] = [
        {"permission": "workspace_readonly", "allowed_tools": ["read_file"]}
    ]
    inherited = AgentPolicy(execution[0].database, execution[1].settings, restricted)
    with pytest.raises(ServiceError) as denied:
        await inherited.parent_for_task(service_verification=True)
    assert denied.value.code == ErrorCode.PERMISSION_DENIED
