"""Permission settings are editable through the API without flattening independent ceilings."""

import pytest

from tests.api.test_run_execution import wait_status
from tests.api.test_settings import app as app
from tests.api.test_settings import client as client
from tests.runtime.test_native_approvals import decide
from tests.runtime.test_native_approvals import reviewed as reviewed


async def patch(client, path, body, key):
    current = await client.get(path)
    return await client.patch(
        path, json=body, headers={"If-Match": current.headers["ETag"], "Idempotency-Key": key}
    )


@pytest.mark.parametrize(
    "value",
    [
        None,
        {"max_level": "admin"},
        {"allowed_tools": "read_file"},
        {"allowed_tools": ["read_file", "read_file"]},
    ],
)
async def test_invalid_permission_patch_leaves_settings_unchanged(client, value):
    before = await client.get("/api/v1/service/settings")
    result = await patch(client, "/api/v1/service/settings", {"permissions": value}, "invalid")
    assert result.status_code == 422
    assert (await client.get("/api/v1/service/settings")).json() == before.json()


async def test_session_api_revocation_prevents_previously_reviewed_file_write(reviewed):
    app, client, run, approval, target, *_ = reviewed
    session = (await client.get(f"/api/v1/sessions/{run['session_id']}")).json()
    response = await patch(
        client,
        f"/api/v1/sessions/{session['id']}",
        {"permission_level": "workspace_readonly"},
        "revoke-write",
    )
    assert response.status_code == 200, response.text
    assert (await decide(client, approval, "approve")).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert not target.exists()
    assert (await app.state.operations.get(approval["operation_id"])).status == "not_started"
