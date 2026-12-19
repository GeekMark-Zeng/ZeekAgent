"""Native workflow compilation executes declared routes and restores durable boundaries."""

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from tests.api.test_workflow_conversion import document as document
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import WorkflowDocument
from zeekagent.modules.agent.internal.workflows.workflow_kernel import compile_workflow
from zeekagent.modules.agent.internal.workflows.workflow_values import (
    WorkflowNodeFailure,
    WorkflowTerminated,
)


def compile(document, outputs, **kwargs):
    calls = []

    def execute(payload):
        calls.append(deepcopy(payload))
        output = outputs[payload["node_id"]]
        if isinstance(output, Exception):
            raise output
        return deepcopy(output)

    runnables = {
        name: RunnableLambda(execute)
        for name, node in document["nodes"].items()
        if node["type"] in {"agent", "mcp_tool", "subgraph"}
    }
    result = compile_workflow(
        WorkflowDocument.model_validate(document),
        runnables,
        {name: "sha256:" + "a" * 64 for name in runnables},
        checkpointer=InMemorySaver(),
        **kwargs,
    )
    return result, calls


@pytest.fixture
def outputs():
    return {
        "draft": {"text": "draft"},
        "score": {"accepted": True},
        "format": {"text": "formatted"},
        "summarize": {"text": "summary"},
    }


@pytest.fixture
def config():
    return {"configurable": {"thread_id": "workflow"}, "recursion_limit": 150}


async def test_all_five_node_shapes_execute_and_approval_restores_without_repeating_calls(
    document, outputs, config
):
    kernel, calls = compile(document, outputs)
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    assert question.value["type"] == "workflow_approval"
    assert question.value["input"] == {"text": "draft"}
    assert [call["node_id"] for call in calls] == ["draft", "score"]
    result = await kernel.graph.ainvoke(Command(resume={question.id: {"approved": True}}), config)
    assert result["workflow_output"] == {"text": "summary"}
    assert [call["node_id"] for call in calls] == ["draft", "score", "format", "summarize"]
    assert kernel.nodes.project(result)["state"] == {"reports": {"summary": "summary"}}
    assert len(result["workflow_records"]) == 6


async def test_loop_limit_pauses_before_reexecuting_body(document, outputs, config):
    outputs["score"] = {"accepted": False}
    kernel, calls = compile(document, outputs)
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    assert question.value["type"] == "workflow_loop_limit"
    assert question.value["iterations"] == 3
    assert len(calls) == 6
    outputs["score"] = {"accepted": True}
    resumed = await kernel.graph.ainvoke(
        Command(resume={question.id: {"action": "continue_once"}}), config
    )
    assert resumed["__interrupt__"][0].value["type"] == "workflow_approval"
    assert len(calls) == 8


@pytest.mark.parametrize(
    ("pause", "answer", "invalid_answer"),
    [
        ("approval", {"approved": True}, {"approved": "yes"}),
        ("loop", {"action": "continue_once"}, {"action": "retry"}),
        (
            "failure",
            {"action": "replace", "output": {"accepted": True}},
            {"action": "replace", "output": {"accepted": "yes"}},
        ),
    ],
)
async def test_native_workflow_pause_describes_its_resume_contract(
    document, outputs, config, pause, answer, invalid_answer
):
    if pause == "loop":
        outputs["score"] = {"accepted": False}
    elif pause == "failure":
        document["nodes"]["score"].pop("on_error")
        outputs["score"] = WorkflowNodeFailure("model_output_invalid", "Invalid response")
    kernel, _ = compile(document, outputs)
    result = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = result["__interrupt__"][0]
    assert question.response_schema is not None
    validator = Draft202012Validator(question.response_schema)
    assert validator.is_valid(answer)
    assert not validator.is_valid(invalid_answer)
    restored = await kernel.graph.aget_state(config)
    assert restored.interrupts[0].response_schema == question.response_schema


async def test_failed_node_replacement_does_not_repeat_external_execution(
    document, outputs, config
):
    document["nodes"]["score"].pop("on_error")
    outputs["score"] = WorkflowNodeFailure("model_output_invalid", "The response was invalid.")
    kernel, calls = compile(document, outputs)
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    assert question.value["type"] == "workflow_node_pause"
    resumed = await kernel.graph.ainvoke(
        Command(resume={question.id: {"action": "replace", "output": {"accepted": True}}}), config
    )
    assert resumed["__interrupt__"][0].value["type"] == "workflow_approval"
    assert [call["node_id"] for call in calls] == ["draft", "score"]


async def test_explicit_retry_creates_a_new_external_invocation(document, outputs, config):
    document["nodes"]["score"].pop("on_error")
    outputs["score"] = WorkflowNodeFailure("temporary", "Temporarily unavailable.")
    kernel, calls = compile(document, outputs)
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    outputs["score"] = {"accepted": True}
    resumed = await kernel.graph.ainvoke(Command(resume={question.id: {"action": "retry"}}), config)
    assert resumed["__interrupt__"][0].value["type"] == "workflow_approval"
    assert [call["node_id"] for call in calls] == ["draft", "score", "score"]
    assert calls[1]["invocation_id"] != calls[2]["invocation_id"]


async def test_unknown_external_result_cannot_follow_skip_policy(document, outputs, config):
    outputs["score"] = ServiceError(ErrorCode.OPERATION_RESULT_UNKNOWN, "Unknown effect.", 409)
    kernel, calls = compile(document, outputs)
    with pytest.raises(ServiceError) as error:
        await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    assert error.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
    assert [call["node_id"] for call in calls] == ["draft", "score"]


async def test_rejected_approval_terminates_before_later_tools(document, outputs, config):
    kernel, calls = compile(document, outputs)
    first = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    question = first["__interrupt__"][0]
    with pytest.raises(WorkflowTerminated):
        await kernel.graph.ainvoke(Command(resume={question.id: {"approved": False}}), config)
    assert [call["node_id"] for call in calls] == ["draft", "score"]


async def test_native_breakpoint_stops_after_public_output_without_repeating_task(
    document, outputs, config
):
    kernel, calls = compile(document, outputs, interrupt_after=["draft"])
    await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    snapshot = await kernel.graph.aget_state(config)
    assert kernel.nodes.project(snapshot.values)["nodes"]["draft"]["output"] == {"text": "draft"}
    assert snapshot.next
    resumed = await kernel.graph.ainvoke(None, config)
    assert resumed["__interrupt__"][0].value["type"] == "workflow_approval"
    assert [call["node_id"] for call in calls] == ["draft", "score"]


def test_unresolved_external_nodes_cannot_get_a_compiled_identity(document):
    with pytest.raises(ServiceError) as error:
        compile_workflow(WorkflowDocument.model_validate(document), {}, {})
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_compiled_document_is_frozen_from_caller_mutation(document, outputs):
    source = WorkflowDocument.model_validate(document)
    runnables = {
        name: RunnableLambda(lambda payload: outputs[payload["node_id"]]) for name in outputs
    }
    kernel = compile_workflow(source, runnables, {name: "sha256:" + "a" * 64 for name in runnables})
    source.initial_state["reports"] = {"changed": "after compilation"}
    assert kernel.nodes.bindings.document.initial_state != source.initial_state


def test_initial_state_cannot_contain_undeclared_channel_fields(document, outputs):
    document["state_schema"]["additionalProperties"] = True
    document["initial_state"] = {"undeclared": 1}
    with pytest.raises(ServiceError) as error:
        compile(document, outputs)
    assert error.value.details["path"] == "/initial_state/undeclared"


def test_state_writes_cannot_target_undeclared_channel_fields(document, outputs):
    document["state_schema"]["additionalProperties"] = {"type": "string"}
    document["nodes"]["summarize"]["state_writes"] = {"undeclared": {"value": "value"}}
    with pytest.raises(ServiceError) as error:
        compile(document, outputs)
    assert error.value.details["path"] == "/nodes/summarize/state_writes/undeclared"


@pytest.mark.parametrize("name", ["workflow_input", "qualified:node", "choice|node"])
async def test_document_node_names_do_not_collide_with_native_channels_or_namespaces(
    document, outputs, config, name
):
    document["nodes"][name] = document["nodes"].pop("draft")
    outputs[name] = outputs.pop("draft")
    document["entry"] = name
    for edge in document["edges"]:
        if edge["from"] == "draft":
            edge["from"] = name
    document["nodes"]["route"]["default_to"] = name
    document["loops"][0]["entry"] = name
    document["loops"][0]["back_edge"]["to"] = name
    for node in document["nodes"].values():
        for binding in node["bindings"].values():
            if "from" in binding:
                binding["from"] = binding["from"].replace("/nodes/draft/", "/nodes/" + name + "/")
    kernel, calls = compile(document, outputs)
    result = await kernel.graph.ainvoke(kernel.initial({"topic": "topic"}), config)
    assert result["__interrupt__"][0].value["type"] == "workflow_approval"
    assert calls[0]["node_id"] == name
