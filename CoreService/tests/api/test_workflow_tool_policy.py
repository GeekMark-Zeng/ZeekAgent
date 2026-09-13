"""Workflow calls enforce frozen identities and current enablement before dispatch."""

from dataclasses import replace

import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_workflow_tool import workflow_tool_api as workflow_tool_api
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document


@pytest.mark.parametrize("reason", ["disabled", "identity", "unknown"])
async def test_invalid_workflow_target_never_dispatches_nodes(
    workflow_tool_api, monkeypatch, reason
):
    app, client, session, workflow, _ = workflow_tool_api
    if reason == "disabled":

        async def disable():
            current = await client.get(f"/api/v1/workflows/{workflow['id']}")
            response = await client.patch(
                f"/api/v1/workflows/{workflow['id']}",
                headers={"If-Match": current.headers["ETag"]},
                json={"enabled": False},
            )
            assert response.status_code == 200, response.text

        workflow["root_callback"] = disable
    elif reason == "identity":
        original = app.state.workflow_versions.factory.build

        async def changed(*args, **kwargs):
            return replace(
                await original(*args, **kwargs), compiled_graph_digest="sha256:" + "0" * 64
            )

        monkeypatch.setattr(app.state.workflow_versions.factory, "build", changed)
    else:
        workflow["id"] = "unadvertised-workflow"
    accepted = (await create_turn(client, session["id"], "invalid-workflow")).json()
    run = await wait_status(
        client,
        accepted["run_id"],
        {"succeeded", "failed", "waiting_input", "paused", "recovery_required"},
    )
    snapshot = (await client.get(f"/api/v1/runs/{run['id']}/snapshot")).json()
    attempts = (await client.get(f"/api/v1/runs/{run['id']}/attempts")).json()["items"]
    assert run["status"] == "succeeded", [attempt.get("error") for attempt in attempts]
    assert snapshot["questions"] == []
    assert not any(item["kind"] == "subagent" for item in snapshot["invocations"])
    assert all(not item["artifact_ids"] for item in snapshot["invocations"])
    results = [
        block
        for item in snapshot["messages"]
        for block in item["content_blocks"]
        if block["type"] == "tool_result"
    ]
    assert len(results) == 1 and results[0]["data"]["status"] == "error"
    assert {"disabled": "disabled", "identity": "frozen version", "unknown": "frozen catalog"}[
        reason
    ] in results[0]["text"]
