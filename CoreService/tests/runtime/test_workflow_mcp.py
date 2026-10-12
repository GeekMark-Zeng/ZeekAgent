"""Workflow MCP nodes retain native approvals, effect receipts, and typed result projection."""

import json
from typing import TypedDict

import pytest
from langchain_core.messages import ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connect, finish_connection, wait_review
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.integrations.test_models import binding
from zeekagent.application.execution import ExecutionJournal
from zeekagent.configuration.mcp_bindings import freeze_tools
from zeekagent.configuration.runtime import RunConfigurationResolver
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderCreate
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.workflows import McpToolNode
from zeekagent.runtime.event_projection import GraphEventProjection
from zeekagent.runtime.file_tools import FileToolMiddleware
from zeekagent.runtime.model_observer import ModelObserver
from zeekagent.runtime.workflow_mcp import WorkflowMcpRunner, workflow_mcp_output
from zeekagent.runtime.workflow_values import WorkflowNodeFailure


@pytest.mark.parametrize(
    ("message", "schema", "expected"),
    [
        (
            ToolMessage(
                content="visible",
                artifact={"structured_content": {"result": 7}},
                tool_call_id="call",
            ),
            {"type": "object"},
            {"result": 7},
        ),
        (ToolMessage(content="123", tool_call_id="call"), {"type": "string"}, "123"),
        (ToolMessage(content="123", tool_call_id="call"), {"type": "integer"}, 123),
        (
            ToolMessage(content='{"result": 7}', tool_call_id="call"),
            {"type": "object"},
            {"result": 7},
        ),
        (ToolMessage(content="[1,2]", tool_call_id="call"), {"type": "array"}, [1, 2]),
        (
            ToolMessage(
                content=[{"type": "image", "url": "https://example.test/image"}],
                tool_call_id="call",
            ),
            {"type": "object"},
            {"content": [{"type": "image", "url": "https://example.test/image"}]},
        ),
    ],
)
def test_native_mcp_output_projection_is_determined_by_schema(message, schema, expected):
    assert workflow_mcp_output(message, schema) == expected


@pytest.mark.parametrize(
    "content", ['{"key":1,"key":2}', '{"key":NaN}', '{"key":1e999}', "invalid"]
)
def test_legacy_mcp_json_rejects_duplicates_nonfinite_values_and_invalid_syntax(content):
    with pytest.raises(WorkflowNodeFailure):
        workflow_mcp_output(ToolMessage(content=content, tool_call_id="call"), {"type": "object"})


def test_mcp_error_result_is_not_an_ordinary_successful_output():
    with pytest.raises(WorkflowNodeFailure) as error:
        workflow_mcp_output(
            ToolMessage(content="Failure", status="error", tool_call_id="call"), {"type": "string"}
        )
    assert error.value.code == "mcp_tool_error"


class McpState(TypedDict):
    output: dict


@pytest.mark.parametrize("mode", ["deepbuild", "plan"])
async def test_workflow_mcp_node_resumes_approval_and_reuses_confirmed_result(
    connections_api, mode
):
    app, client, server, session, sent, remote = connections_api
    if mode == "plan":

        @remote.tool(name="ping", annotations={"readOnlyHint": True})
        async def readonly_ping() -> str:
            """Return a status without declared writes."""
            return "ready"

    await connect(connections_api)
    approval = await wait_review(connections_api)
    assert (await decide(client, approval)).status_code == 200
    await finish_connection(connections_api)
    tool = (await client.get(f"/api/v1/mcp-servers/{server['id']}/tools")).json()["items"][0]
    enabled = await client.patch(
        f"/api/v1/mcp-tools/{tool['id']}",
        headers={"If-Match": f'"{tool["version"]}"'},
        json={"enabled": True, "catalog_digest": tool["catalog_digest"]},
    )
    assert enabled.status_code == 200
    await app.state.providers.create(
        ProviderCreate(
            definition=binding("openai_chat").provider, write_scope={"scope": "user"}, enabled=True
        ),
        "provider",
    )
    app.state.runs.prepare_configuration = RunConfigurationResolver(
        app.state.connections.business, app.state.mcp_connections.settings
    ).prepare
    await app.state.runs.create_turn(
        session["id"],
        TurnCreate(
            mode=mode,
            input={"content_blocks": [{"type": "text", "text": "Run the workflow."}]},
            model_ref="test/test-model",
        ),
        "workflow",
    )
    run = await app.state.runs.claim("workflow")
    config = await app.state.runs.configuration(run.id)
    journal = ExecutionJournal(app.state.connections.business)
    invocation = await journal.begin_invocation(
        run.id, run.generation, "workflow-root", kind="workflow"
    )
    attempt = await journal.begin_attempt(invocation.id, "workflow-attempt", kind="graph")
    observer = ModelObserver(journal, invocation.id, parent_attempt_id=attempt.id)
    parent = FileToolMiddleware(
        run,
        config,
        app.state.mcp_connections.settings,
        observer,
        GraphEventProjection(observer),
        app.state.processes,
        app.state.credentials,
        mcp_connections=app.state.mcp_connections,
    )
    await parent.prepare()
    selected = (await freeze_tools(app.state.mcp_servers.catalog, None))[0]
    schema = selected.tool.output_schema or {"type": "string"}
    node = McpToolNode(
        type="mcp_tool",
        server_ref=server["id"],
        tool_name=selected.tool.name,
        input_schema=selected.tool.input_schema,
        output_schema=schema,
        bindings={},
    )
    runner = WorkflowMcpRunner(app.state.mcp_connections, parent, parent.check_generation)

    async def execute(state):
        return {"output": await runner.execute_node(node, selected, {}, "native-node", schema)}

    graph = (
        StateGraph(McpState)
        .add_node("mcp", execute)
        .add_edge(START, "mcp")
        .add_edge("mcp", END)
        .compile(checkpointer=app.state.connections.saver)
    )
    native_config = {"configurable": {"thread_id": run.thread_id}}
    if mode == "plan":
        with pytest.raises(ServiceError) as error:
            await graph.ainvoke({}, native_config)
        assert error.value.code == ErrorCode.PERMISSION_DENIED
        assert not (await app.state.runs.get(run.id)).pending_approval_ids
        assert not any(
            item.method == "POST" and json.loads(item.content).get("method") == "tools/call"
            for item in sent
        )
        return
    first = await graph.ainvoke({}, native_config)
    question = first["__interrupt__"][0]
    assert question.value["kind"] == "approval"
    approval = await app.state.approvals.get(question.value["approval_id"])
    assert (await decide(client, approval)).status_code == 200
    result = await graph.ainvoke(
        Command(resume={question.id: {"approval_id": approval.id, "status": "approved"}}),
        native_config,
    )
    assert result["output"] == {"result": "ready"}
    assert await runner.execute_node(node, selected, {}, "native-node", schema) == result["output"]
    assert (
        len(
            [
                request
                for request in sent
                if request.method == "POST"
                and json.loads(request.content).get("method") == "tools/call"
            ]
        )
        == 1
    )
