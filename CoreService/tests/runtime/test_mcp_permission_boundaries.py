"""MCP exposure, edited JSON types and live revocation share the real native dispatch path."""

import pytest

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.runtime.test_edited_approvals import decision, next_review
from tests.runtime.test_mcp_tools import ModelTransport
from tests.runtime.test_mcp_tools import mcp_agent as mcp_agent


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ModelTransport(), "readonly": True}], indirect=True
)
@pytest.mark.parametrize("override", [False, True])
async def test_plan_never_exposes_readonly_mcp_even_when_an_override_requests_it(
    mcp_agent, override
):
    fixture, tool = mcp_agent
    app, client, _, session, sent, _ = fixture
    if override:
        created = await client.post(
            "/api/v1/agents",
            headers={"Idempotency-Key": "plan-override"},
            json={
                "definition": {
                    "name": "plan",
                    "type": "main",
                    "extends": "builtin",
                    "tools": ["mcp:*"],
                    "permission": "full",
                },
                "write_scope": {"scope": "user"},
                "enabled": True,
            },
        )
        assert created.status_code == 201, created.text
        assert not any(name.startswith("mcp:") for name in created.json()["effective_tools"])
    count = len(sent)
    accepted = await client.post(
        f"/api/v1/sessions/{session['id']}/turns",
        headers={"Idempotency-Key": "plan-readonly"},
        json={
            "mode": "plan",
            "input": {"content_blocks": [{"type": "text", "text": "Plan the task."}]},
        },
    )
    assert accepted.status_code == 202, accepted.text
    run = await wait_status(
        client, accepted.json()["run_id"], {"waiting_approval", "succeeded", "failed"}
    )
    assert run["status"] == "succeeded", run
    assert tool["id"] not in {
        item["function"]["name"]
        for item in app.state.mcp_test_transport.requests[-1].get("tools", [])
    }
    assert len(sent) == count
    assert app.state.mcp_test_calls == []


@pytest.mark.parametrize(
    "connections_api",
    [{"model_transport": ModelTransport({"value": False}), "typed_edit": True}],
    indirect=True,
)
async def test_edit_false_to_zero_preserves_json_type_and_dispatches_only_the_edit(mcp_agent):
    fixture, _ = mcp_agent
    app, client, _, session, _, _ = fixture
    accepted = (await create_turn(client, session["id"], "typed-edit")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    original = (await app.state.approvals.get(run["pending_approval_ids"][0])).model_dump(
        mode="json"
    )
    assert original["editable_args"] == {"value": False}
    edited = await decision(client, original, "edit", "false-to-zero", edited_args={"value": 0})
    assert edited.status_code == 200, edited.text
    pending = await next_review(client, run["id"], 2)
    assert type(pending["editable_args"]["value"]) is int
    assert app.state.mcp_test_calls == []
    assert (await decision(client, pending, "approve", "approve-zero")).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert app.state.mcp_test_calls == [{"value": 0, "type": "int"}]


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
@pytest.mark.parametrize("revoke", ["server", "agent", "tools"])
async def test_reviewed_mcp_does_not_dispatch_after_live_permission_is_revoked(mcp_agent, revoke):
    fixture, _ = mcp_agent
    app, client, server, session, sent, _ = fixture
    if revoke == "tools":
        override = await client.post(
            "/api/v1/agents",
            json={
                "definition": {"name": "deepbuild", "type": "main", "extends": "builtin"},
                "write_scope": {"scope": "user"},
            },
            headers={"Idempotency-Key": "revocable-agent"},
        )
        assert override.status_code == 201
    accepted = (await create_turn(client, session["id"], "revoke")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    count = len(sent)
    if revoke == "server":
        current = await client.get(f"/api/v1/mcp-servers/{server['id']}")
        result = await client.patch(
            f"/api/v1/mcp-servers/{server['id']}",
            headers={"If-Match": current.headers["ETag"]},
            json={"enabled": False},
        )
    elif revoke == "agent":
        binding = (await app.state.runs.configuration(run["id"])).agent_binding
        current = await client.get(f"/api/v1/agents/{binding.id}")
        result = await client.patch(
            f"/api/v1/agents/{binding.id}",
            headers={"If-Match": current.headers["ETag"]},
            json={"enabled": False},
        )
    else:
        binding = (await app.state.runs.configuration(run["id"])).agent_binding
        current = await client.get(f"/api/v1/agents/{binding.id}")
        result = await client.patch(
            f"/api/v1/agents/{binding.id}",
            headers={"If-Match": current.headers["ETag"]},
            json={"definition": {**current.json()["definition"], "tools": []}},
        )
    assert result.status_code in {200, 201}, result.text
    assert (await decide(client, approval)).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] in {"succeeded", "failed"}, final
    assert len(sent) == count
    assert (await app.state.operations.get(approval.operation_id)).status == "not_started"
