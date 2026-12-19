"""The workflow factory binds real runtime adapters while compilation stays effect-free."""

import asyncio
from copy import deepcopy

import pytest
from langgraph.types import Command

from tests.api.test_events import app as app
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.persistence.test_workflow_versions import save
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_workflow_agents import prepare
from zeekagent.adapters.engines.langgraph.workflows.workflow_context import WorkflowExecutionContext
from zeekagent.adapters.engines.langgraph.workflows.workflow_factory import WorkflowGraphFactory
from zeekagent.adapters.storage.internal.persistence.workflow_versions import (
    WorkflowVersionRepository,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflow_identity import dependency_digests
from zeekagent.domain.workflow_resources import WorkflowDependencies
from zeekagent.domain.workflows import WorkflowDocument


async def build(execution):
    run, config, agent, node, runner, _ = await prepare(execution)
    document = WorkflowDocument.model_validate(
        {
            "schema_version": "zeek.workflow/1",
            "id": "agent-flow",
            "version": "1",
            "input_schema": node.input_schema,
            "output_schema": node.output_schema,
            "state_schema": {"type": "object", "additionalProperties": False},
            "nodes": {"work": node.model_dump(by_alias=True)},
            "entry": "work",
            "edges": [{"from": "work", "to": "END"}],
            "output_bindings": {"text": {"from": "/nodes/work/output/text"}},
        }
    )
    dependencies = WorkflowDependencies(agents={"work": agent})
    dependencies.digests = dependency_digests(dependencies)
    factory = WorkflowGraphFactory(WorkflowVersionRepository(execution[0].database), 64, 100_000)
    kernel = await factory.build(
        document, dependencies, "version", checkpointer=execution[1].connections.saver
    )
    return run, runner, dependencies, kernel


async def test_compilation_never_calls_models_and_native_context_dispatches_the_frozen_agent(
    execution,
):
    run, runner, dependencies, kernel = await build(execution)
    assert execution[3] == []
    old = dependencies.agents["work"]
    dependencies.agents["work"] = old.model_copy(
        update={
            "definition": old.definition.model_copy(
                update={"system_prompt": "CHANGED_AFTER_COMPILATION"}
            )
        }
    )

    async def respond(payload):
        assert "CHANGED_AFTER_COMPILATION" not in str(payload["messages"])
        return json_stream({"output": {"text": "Factory result"}})

    transport(execution, respond)
    authorized = []

    async def authorize(version_id):
        authorized.append(version_id)
        await runner.parent.check_generation()

    context = WorkflowExecutionContext(
        execution[1], runner.parent, runner.scope, authorize, asyncio.Semaphore(2)
    )
    result = await kernel.graph.ainvoke(
        kernel.initial({"topic": "topic"}),
        {"configurable": {"thread_id": run.thread_id}},
        context=context,
    )
    assert result["workflow_output"] == {"text": "Factory result"}
    assert authorized and set(authorized) == {"version"}
    assert not context.agents  # Completed native runners are not retained in memory.


async def test_external_nodes_refuse_execution_without_service_owned_context(execution):
    run, _, _, kernel = await build(execution)
    with pytest.raises(ServiceError) as error:
        await kernel.graph.ainvoke(
            kernel.initial({"topic": "topic"}), {"configurable": {"thread_id": run.thread_id}}
        )
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    assert execution[3] == []


async def test_factory_loads_and_exposes_exact_immutable_subgraph(app, approval_document):
    child, _ = await save(app, approval_document)
    parent = deepcopy(approval_document)
    parent["id"] = "parent"
    parent["nodes"]["approve"] = {
        "type": "subgraph",
        "workflow_ref": child.workflow_id,
        "workflow_digest": child.compiled_graph_digest,
        "input_schema": {"$ref": "#/$defs/Topic"},
        "output_schema": {"$ref": "#/$defs/Draft"},
        "bindings": {"topic": {"from": "/input/topic"}},
    }
    dependencies = WorkflowDependencies(
        subgraphs={"approve": child}, digests={"approve": child.compiled_graph_digest}
    )
    factory = WorkflowGraphFactory(
        WorkflowVersionRepository(app.state.connections.business), 64, 100_000
    )
    kernel = await factory.build(
        WorkflowDocument.model_validate(parent),
        dependencies,
        "parent-version",
        checkpointer=app.state.connections.saver,
    )
    assert "approve" in dict(kernel.graph.get_subgraphs())
    config = {"configurable": {"thread_id": "factory-parent"}}
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    result = await kernel.graph.ainvoke(
        Command(resume={question.id: {"approved": True, "text": "Nested output"}}), config
    )
    assert result["workflow_output"] == {"text": "Nested output"}
