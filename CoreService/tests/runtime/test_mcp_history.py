"""Historical MCP groups remain usable by checkpoint preview APIs."""

import pytest

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.api.test_run_execution import create_turn, wait_status
from tests.runtime.test_mcp_tools import ModelTransport
from tests.runtime.test_mcp_tools import mcp_agent as mcp_agent


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
async def test_completed_mcp_history_is_available_for_context_controls(mcp_agent):
    (app, client, _, session, _, _), _ = mcp_agent
    accepted = (await create_turn(client, session["id"], "mcp-history")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
    assert run["status"] == "waiting_approval", run
    approval = await app.state.approvals.get(run["pending_approval_ids"][0])
    assert (await decide(client, approval)).status_code == 200
    run = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert run["status"] == "succeeded", run
    points = (await client.get(f"/api/v1/sessions/{session['id']}/checkpoints")).json()["items"]
    point = max(points, key=lambda item: item["superstep"])
    response = await client.post(
        f"/api/v1/runs/{run['id']}/resume-previews",
        json={
            "expected_generation": run["generation"],
            "checkpoint_ref": point["checkpoint_ref"],
        },
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "replay"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["impact_digest"].startswith("sha256:")
