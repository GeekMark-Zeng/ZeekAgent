"""Public session permissions are versioned and independent of shared workspace settings."""

from tests.api.contracts import assert_design_schema
from tests.api.test_session_starts import body
from tests.api.test_session_starts import start_service as start_service


async def test_change_permission_while_running_without_changing_run_generation(start_service):
    _, client, controls, *_ = start_service
    controls["main_release"].clear()
    controls["release"].clear()
    first = await client.post(
        "/api/v1/sessions",
        json=body(permission_level="workspace_readonly"),
        headers={"Idempotency-Key": "permission"},
    )
    assert first.status_code == 201, first.text
    started = first.json()
    assert started["session"]["permission_level"] == "workspace_readonly"
    assert_design_schema("SessionStarted", started)
    await controls["main_entered"].wait()
    session_path = f"/api/v1/sessions/{started['session']['id']}"
    run_path = f"/api/v1/runs/{started['run']['run_id']}"
    before = (await client.get(run_path)).json()
    current = await client.get(session_path)
    response = await client.patch(
        session_path,
        json={"permission_level": "full"},
        headers={"If-Match": current.headers["etag"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["permission_level"] == "full"
    assert_design_schema("Session", response.json())
    after = (await client.get(run_path)).json()
    assert after["id"] == before["id"]
    assert after["generation"] == before["generation"]
    assert after["status"] == "running"
    stale = await client.patch(
        session_path,
        json={"permission_level": "workspace_readonly"},
        headers={"If-Match": current.headers["etag"]},
    )
    assert stale.status_code == 412
    invalid = await client.patch(
        session_path,
        json={"permission_level": None},
        headers={"If-Match": response.headers["etag"]},
    )
    assert invalid.status_code == 422
