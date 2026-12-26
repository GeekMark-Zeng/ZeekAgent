"""Explicit workflow MCP nodes use only a settled tool receipt."""

import pytest

from tests.compatibility.native_service import post, resource
from tests.compatibility.test_native_approval_edits import decide
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_mcp_questions import Bridge, sample
from tests.compatibility.test_native_runtime import FINAL, response
from tests.compatibility.test_native_workflow_acceptance import configure, document
from tests.compatibility.test_native_workflow_acceptance import pytestmark as pytestmark


def invoke(tmp_path, monkeypatch, payload, *, approve=True, inline=False):
    output = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    exchange = Bridge.mcp

    def structured(bridge, method, path, message):
        reply = exchange(bridge, method, path, message)
        if message["method"] == "tools/list":
            reply["result"]["tools"][0]["outputSchema"] = output
        return reply

    monkeypatch.setattr(Bridge, "mcp", structured)
    original = Bridge.model

    def call_workflow(bridge, body):
        if not hasattr(bridge, "workflow_id"):
            return original(bridge, body)
        if scope := _scope_request(body):
            return scope
        if "run_workflow" not in {item["function"]["name"] for item in body["tools"]}:
            return response(tool="search_tools", name="discover", query="run_workflow", load=True)
        return response(
            tool="run_workflow",
            name="invoke",
            workflow_id=bridge.workflow_id,
            input={"topic": "sample"},
        )

    if inline:
        monkeypatch.setattr(Bridge, "model", call_workflow)
    with sample(tmp_path) as bridge:
        configure(bridge.client)
        before = len(bridge.messages)
        bridge.next = {"content": [{"type": "text", "text": "Display text only."}], **payload}
        spec = document(scoped=False)
        spec["nodes"]["generate"] = {
            "type": "mcp_tool",
            "server_ref": bridge.tool["server_id"],
            "tool_name": "ping",
            "input_schema": {
                "type": "object",
                "required": ["record"],
                "properties": {"record": {"type": "string"}},
            },
            "output_schema": output,
            "bindings": {"record": {"from": "/input/topic"}},
        }
        workflow = post(
            bridge.client,
            "/workflows",
            {
                "name": "Direct check",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "document": spec,
            },
        )
        if inline:
            bridge.workflow_id = workflow["id"]
            job = post(
                bridge.client,
                f"/sessions/{bridge.session}/turns",
                {
                    "input": {
                        "content_blocks": [
                            {"type": "text", "text": "Use the Direct check workflow."}
                        ]
                    },
                    "development_action": "new",
                },
                status=202,
            )
        else:
            job = post(
                bridge.client,
                f"/workflows/{workflow['id']}/runs",
                {
                    "version_id": workflow["current_version_id"],
                    "session_id": bridge.session,
                    "input": {"topic": "sample"},
                },
                status=202,
            )
        path = "/runs/" + job["run_id"]
        pending = resource(bridge.client, path, FINAL)
        assert pending["status"] == "waiting_approval" and not bridge.rounds, pending
        (ticket,) = pending["pending_approval_ids"]
        if approve:
            bridge.approve(ticket)
        else:
            decide(bridge, resource(bridge.client, "/approvals/" + ticket), "reject", "decline")
        done = resource(
            bridge.client, path, tuple(status for status in FINAL if status != "waiting_approval")
        )
        assert len(bridge.messages) == before
        actors = resource(bridge.client, path + "/invocations")["items"]
        return done, actors, bridge.rounds


@pytest.mark.parametrize("field", ["structuredContent", "structured_content"])
def test_explicit_tool_node_returns_only_approved_structured_content(tmp_path, monkeypatch, field):
    done, actors, rounds = invoke(tmp_path, monkeypatch, {field: {"text": "Admitted."}})
    assert done["status"] == "succeeded", done
    assert len(rounds) == 1 and rounds[0]["arguments"] == {"record": "sample"}
    assert len(actors) == 2 and all(
        a["kind"] == "workflow" and a["status"] == "succeeded" for a in actors
    )
    assert all(a["structured_result"]["output"] == {"text": "Admitted."} for a in actors)


@pytest.mark.parametrize("inline", [False, True])
def test_a_rejected_mcp_action_does_not_call_or_release_the_node(tmp_path, monkeypatch, inline):
    done, actors, rounds = invoke(
        tmp_path,
        monkeypatch,
        {"structuredContent": {"text": "Unused."}},
        approve=False,
        inline=inline,
    )
    assert done["status"] == "waiting_input" and not rounds
    assert "Unused." not in str(actors)


def test_a_tool_error_cannot_release_even_a_schema_valid_payload(tmp_path, monkeypatch):
    done, actors, rounds = invoke(
        tmp_path, monkeypatch, {"isError": True, "structuredContent": {"text": "Withheld."}}
    )
    assert done["status"] == "waiting_input" and len(rounds) == 1
    assert "Withheld." not in str(actors)


def test_missing_required_structured_output_needs_reconciliation(tmp_path, monkeypatch):
    done, actors, rounds = invoke(tmp_path, monkeypatch, {})
    assert done["status"] == "recovery_required" and len(rounds) == 1
    assert "Display text only." not in str(actors)
