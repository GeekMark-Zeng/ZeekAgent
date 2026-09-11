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


async def test_service_permission_patch_preserves_unspecified_fields_and_can_clear_tool_list(
    client,
):
    path = "/api/v1/service/settings"
    initial = await client.get(path)
    assert initial.json()["permissions"] == {
        "automatic_level": "workspace_full",
        "max_level": "full",
        "allowed_tools": None,
    }
    updated = await patch(
        client,
        path,
        {"permissions": {"max_level": "workspace_readonly", "allowed_tools": ["read_file"]}},
        "limit",
    )
    assert updated.status_code == 200, updated.text
    cleared = await patch(client, path, {"permissions": {"allowed_tools": None}}, "clear")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["permissions"] == {
        "automatic_level": "workspace_full",
        "max_level": "workspace_readonly",
        "allowed_tools": None,
    }
    assert not any(
        item["code"] == "settings_restart_required" for item in cleared.json()["diagnostics"]
    )


async def test_workspace_permissions_preserve_the_user_ceiling_as_a_separate_layer(
    client, tmp_path
):
    user = await patch(
        client,
        "/api/v1/service/settings",
        {"permissions": {"max_level": "workspace_readonly", "allowed_tools": ["read_file"]}},
        "user",
    )
    assert user.status_code == 200, user.text
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            headers={"Idempotency-Key": "workspace"},
            json={"root_path": str(root)},
        )
    ).json()
    path = f"/api/v1/workspaces/{workspace['id']}/configuration"
    changed = await patch(
        client, path, {"permissions": {"max_level": "full", "allowed_tools": None}}, "project"
    )
    assert changed.status_code == 200, changed.text
    effective = changed.json()["effective"]
    assert effective["permissions"]["max_level"] == "full"
    assert effective["permission_layers"]["user"] == user.json()["permissions"]
    assert effective["permission_layers"]["workspace"] == effective["permissions"]
    assert (await client.get("/api/v1/service/settings")).json()["permissions"] == user.json()[
        "permissions"
    ]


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


async def test_workspace_api_revocation_prevents_previously_reviewed_file_write(reviewed):
    app, client, run, approval, target, *_ = reviewed
    session = (await client.get(f"/api/v1/sessions/{run['session_id']}")).json()
    response = await patch(
        client,
        f"/api/v1/workspaces/{session['workspace_id']}/configuration",
        {"permissions": {"max_level": "workspace_readonly"}},
        "revoke-write",
    )
    assert response.status_code == 200, response.text
    assert (await decide(client, approval, "approve")).status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert not target.exists()
    assert (await app.state.operations.get(approval["operation_id"])).status == "not_started"
