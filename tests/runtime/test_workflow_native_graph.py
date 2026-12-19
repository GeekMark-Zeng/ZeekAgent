"""Native joins, subgraph visibility, and SQLite checkpoints retain workflow semantics."""

import asyncio
from copy import deepcopy

import pytest
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.errors import NodeTimeoutError
from langgraph.types import Command

from tests.api.test_workflow_conversion import document as document
from tests.application.test_workflow_flow import diamond as diamond
from tests.application.test_workflow_flow import parallel as parallel
from tests.runtime.test_workflow_kernel import compile
from tests.runtime.test_workflow_kernel import config as config
from tests.runtime.test_workflow_kernel import outputs as outputs
from zeekagent.adapters.engines.langgraph.workflows.workflow_kernel import compile_workflow
from zeekagent.domain.workflows import WorkflowDocument


async def test_native_fanout_all_join_executes_once_after_unequal_branches(parallel, config):
    parallel["nodes"]["extra"] = deepcopy(parallel["nodes"]["right"])
    parallel["edges"] = [
        edge for edge in parallel["edges"] if edge != {"from": "right", "to": "join"}
    ]
    parallel["edges"].extend([{"from": "right", "to": "extra"}, {"from": "extra", "to": "join"}])
    outputs = {name: {"text": name} for name in ("route", "left", "right", "extra")}
    outputs["join"] = {"accepted": True}
    kernel, calls = compile(parallel, outputs)
    result = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    assert result["workflow_output"] == {"text": "done"}
    assert [call["node_id"] for call in calls].count("join") == 1
    assert calls[-1]["node_id"] == "join"
    assert len(result["workflow_records"]) == 5


async def test_native_any_join_keeps_each_superstep_activation(parallel, config):
    parallel["nodes"]["extra"] = deepcopy(parallel["nodes"]["right"])
    parallel["nodes"]["join"]["join"] = "any"
    parallel["edges"] = [
        edge for edge in parallel["edges"] if edge != {"from": "right", "to": "join"}
    ]
    parallel["edges"].extend([{"from": "right", "to": "extra"}, {"from": "extra", "to": "join"}])
    outputs = {name: {"text": name} for name in ("route", "left", "right", "extra")}
    outputs["join"] = {"accepted": True}
    kernel, calls = compile(parallel, outputs)
    result = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    joins = [
        record for record in result["workflow_records"].values() if record["node_id"] == "join"
    ]
    assert len(joins) == 2
    assert joins[0]["invocation_id"] != joins[1]["invocation_id"]
    assert result["workflow_output"] == {"text": "done"}


async def test_explicit_subgraph_is_visible_and_resumes_internal_approval(
    document, outputs, config
):
    child_document = deepcopy(document)
    child_document.update(
        id="child",
        input_schema={"$ref": "#/$defs/Draft"},
        loops=[],
        reducers={},
        nodes={
            "confirm": {
                "type": "approval",
                "prompt": "Confirm child output",
                "decision_field": "approved",
                "input_schema": {"$ref": "#/$defs/Draft"},
                "output_schema": {
                    "type": "object",
                    "properties": {"approved": {"type": "boolean"}, "text": {"type": "string"}},
                    "required": ["approved", "text"],
                },
                "bindings": {"text": {"from": "/input/text"}},
            }
        },
        entry="confirm",
        edges=[{"from": "confirm", "to": "END"}],
        output_bindings={"text": {"from": "/nodes/confirm/output/text"}},
    )
    child = compile_workflow(WorkflowDocument.model_validate(child_document), {}, {})
    child_runnable = (
        RunnableLambda(lambda payload: child.initial(payload["input"]))
        | child.graph
        | RunnableLambda(lambda state: state["workflow_output"])
    )
    calls = []

    def execute(payload):
        calls.append(payload["node_id"])
        return outputs[payload["node_id"]]

    runnables = {name: RunnableLambda(execute) for name in ("draft", "score", "format")}
    runnables["summarize"] = child_runnable
    from langgraph.checkpoint.memory import InMemorySaver

    parent = compile_workflow(
        WorkflowDocument.model_validate(document),
        runnables,
        {name: "sha256:" + "a" * 64 for name in runnables},
        checkpointer=InMemorySaver(),
    )
    assert "summarize" in dict(parent.graph.get_subgraphs())
    first = await parent.graph.ainvoke(parent.initial({"topic": "topic"}), config)
    first_question = first["__interrupt__"][0]
    nested = await parent.graph.ainvoke(
        Command(resume={first_question.id: {"approved": True}}), config
    )
    nested_question = nested["__interrupt__"][0]
    assert nested_question.value["node_id"] == "confirm"
    result = await parent.graph.ainvoke(
        Command(resume={nested_question.id: {"approved": True, "text": "child result"}}), config
    )
    assert result["workflow_output"] == {"text": "child result"}
    assert calls == ["draft", "score", "format"]


async def test_fresh_compiler_restores_same_sqlite_execution_without_repeating_completed_nodes(
    tmp_path, document, outputs, config
):
    path = str(tmp_path / "workflow.db")
    calls = []

    def execute(payload):
        calls.append(payload["node_id"])
        return outputs[payload["node_id"]]

    runnables = {name: RunnableLambda(execute) for name in outputs}
    identities = {name: "sha256:" + "a" * 64 for name in runnables}
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        first = compile_workflow(
            WorkflowDocument.model_validate(document), runnables, identities, checkpointer=saver
        )
        state = await first.graph.ainvoke(first.initial({"topic": "topic"}), config)
        question = state["__interrupt__"][0]
        first_digest = first.compiled_graph_digest
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        restored = compile_workflow(
            WorkflowDocument.model_validate(document), runnables, identities, checkpointer=saver
        )
        assert restored.compiled_graph_digest == first_digest
        result = await restored.graph.ainvoke(
            Command(resume={question.id: {"approved": True}}), config
        )
        assert result["workflow_output"] == {"text": "summary"}
    assert calls == ["draft", "score", "format", "summarize"]


async def test_native_node_timeout_cancels_awaited_work_before_later_nodes(
    document, outputs, config
):
    document["nodes"]["draft"]["timeout_seconds"] = 1
    cancelled = asyncio.Event()
    calls = []

    async def execute(payload):
        calls.append(payload["node_id"])
        if payload["node_id"] == "draft":
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return outputs[payload["node_id"]]

    runnables = {name: RunnableLambda(execute) for name in outputs}
    kernel = compile_workflow(
        WorkflowDocument.model_validate(document),
        runnables,
        {name: "sha256:" + "a" * 64 for name in runnables},
    )
    with pytest.raises(NodeTimeoutError):
        await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    assert cancelled.is_set()
    assert calls == ["draft"]
