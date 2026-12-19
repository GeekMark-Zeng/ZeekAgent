"""Explicit workflow Agent nodes retain their own permission policy in modern-mode sessions."""

import asyncio
import json

import pytest
from langgraph.graph import END, START, StateGraph

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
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
from zeekagent.adapters.engines.langgraph.workflows.workflow_agents import WorkflowAgentRunner
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_selection import (
    bind_definition,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.runtime import (
    RunConfigurationResolver,
)
from zeekagent.domain.workflows import AgentNode


@pytest.mark.parametrize(
    "permission,writable",
    [
        ("workspace_full", True),
        ("workspace_readonly", False),
    ],
)
async def test_standalone_workflow_agent_writes_only_when_its_node_permits(
    execution, tmp_path, permission, writable
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    resolver = RunConfigurationResolver(runs.database, driver.settings)

    async def prepare(session, request):
        value = await resolver.prepare(session, request, conversation=False)
        return value.model_copy(update={"task_scope_required": True})

    runs.prepare_configuration = prepare
    await accept(runs, session)
    run = await runs.claim("standalone-workflow")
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
    catalog = AgentPolicy(runs.database, driver.settings, config).catalog
    candidates = await catalog.available(config.workspace_id)
    agent = bind_definition(
        next(item for item in candidates if item.source.qualified_name == "builtin:zeekagent"),
        candidates,
    )
    output = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    node = AgentNode.model_validate(
        {
            "type": "agent",
            "agent_ref": agent.id,
            "model_ref": None,
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
            "output_schema": output,
            "bindings": {},
            "tools": ["write_file"],
            "permission": permission,
            "write_scope": {
                "allow": [
                    {"kind": "file", "path": "workflow.txt", "operations": ["create", "write"]}
                ],
                "deny": [],
            },
            "prompt": "Write the requested workflow output file.",
        }
    )
    observed = []

    async def respond(payload):
        tools = [item for item in payload["messages"] if item["role"] == "tool"]
        if not tools:
            return tool_stream(
                [("write_file", {"path": "workflow.txt", "content": "workflow output"})]
            )
        observed.extend(tools)
        return json_stream({"output": {"text": "Complete"}})

    transport(execution, respond)

    async def authorize():
        await parent.check_generation()

    runner = WorkflowAgentRunner(
        driver, parent, ModelCallScope(), authorize, asyncio.Semaphore(1), output
    )

    async def execute(state):
        return {
            "result": await runner.execute_node(
                node,
                agent,
                config.model_binding,
                [],
                {},
                "workflow-write-node",
            )
        }

    graph = (
        StateGraph(dict)
        .add_node("write", execute)
        .add_edge(START, "write")
        .add_edge("write", END)
        .compile()
    )
    result = await graph.ainvoke({}, {"configurable": {"thread_id": run.thread_id}})
    assert result["result"] == {"text": "Complete"}
    target = parent.files.target("workflow.txt")
    if writable:
        assert target.read_text() == "workflow output"
        assert json.loads(observed[-1]["content"])["path"] == "workflow.txt"
    else:
        assert not target.exists()
        assert observed[-1]["content"] == "Writing is prohibited by frozen agent."
    assert config.agent_binding.definition.name == "zeekagent"
    assert config.task_scope_required
    assert config.development_id is not None
