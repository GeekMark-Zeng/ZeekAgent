"""Settings edits preserve source content, independent revisions, and scope boundaries."""

import json

import httpx
import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from tests.session_seeds import seed_session
from zeekagent.api.app import create_app
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize(
    "section,field,value",
    [
        ("context", "trigger_fraction", 0.85),
        ("context", "summary_max_output_tokens", 2048),
        ("context", "summary_chunk_tokens", 8192),
        ("pipeline", "intent_max_output_tokens", None),
        ("memory", "max_injected_tokens", 2048),
    ],
)
async def test_removed_token_settings_are_absent_and_rejected_without_mutation(
    client, section, field, value
):
    current = await client.get("/api/v1/service/settings")
    assert field not in current.json()[section]
    response = await client.patch(
        "/api/v1/service/settings",
        json={section: {field: value}},
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": f"removed-{field}"},
    )
    assert response.status_code == 422, response.text
    assert (await client.get("/api/v1/service/settings")).json() == current.json()


async def test_installation_limits_are_configurable_and_report_restart_boundary(client, app):
    before = await client.get("/api/v1/service/settings")
    changed = await client.patch(
        "/api/v1/service/settings",
        json={"installations": {"max_files": 31}},
        headers={"If-Match": before.headers["ETag"], "Idempotency-Key": "install-limits"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["installations"]["max_files"] == 31
    assert (
        changed.json()["installations"]["max_package_bytes"]
        == before.json()["installations"]["max_package_bytes"]
    )
    assert app.state.settings.installations.max_files != 31
    assert "installations" in changed.json()["diagnostics"][0]["details"]["sections"]


async def test_service_settings_merge_nested_patch_and_replay_original_response(client, app):
    initial = await client.get("/api/v1/service/settings")
    assert initial.status_code == 200, initial.text
    assert_design_schema("ServiceSettings", initial.json())
    assert "run_active_seconds" not in initial.json()["limits"]
    assert (await client.get("/api/v1/service/settings")).json() == initial.json()
    response = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "limits"},
        json={
            "limits": {"tool_timeout_seconds": 31},
            "memory": {"retrieval_enabled": False},
            "default_model_ref": "future/model",
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["version"] == initial.json()["version"] + 1
    assert result["limits"]["tool_timeout_seconds"] == 31
    assert (
        result["limits"]["concurrent_model_requests"]
        == initial.json()["limits"]["concurrent_model_requests"]
    )
    assert result["memory"]["retrieval_enabled"] is False
    assert result["default_model_ref"] == "future/model"
    assert result["diagnostics"][0]["code"] == "settings_restart_required"
    repeated = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "limits"},
        json={
            "limits": {"tool_timeout_seconds": 31},
            "memory": {"retrieval_enabled": False},
            "default_model_ref": "future/model",
        },
    )
    assert repeated.json() == result
    stale = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "stale"},
        json={"default_model_ref": None},
    )
    assert stale.status_code == 412
    cleared = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": response.headers["ETag"], "Idempotency-Key": "clear-model"},
        json={"default_model_ref": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["default_model_ref"] is None
    path = app.state.settings_service.running.data_dir / "config.yaml"
    stored = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert stored["settings"]["limits"] == {"tool_timeout_seconds": 31}
    assert stored["settings"]["memory"] == {"retrieval_enabled": False}


async def test_workspace_settings_inherit_user_values_and_preserve_unrelated_fields(
    client, app, tmp_path
):
    initial = await client.get("/api/v1/service/settings")
    user = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "user-model"},
        json={"default_model_ref": "user/model", "memory": {"top_k": 7}},
    )
    assert user.status_code == 200, user.text
    root = tmp_path / "project"
    (root / ".zeek").mkdir(parents=True)
    path = root / ".zeek/config.yaml"
    path.write_text(
        json.dumps({"settings": {"permissions": {"max_level": "workspace_readonly"}}}),
        encoding="utf-8",
    )
    workspace = await client.post(
        "/api/v1/workspaces",
        headers={"Idempotency-Key": "workspace"},
        json={"root_path": str(root)},
    )
    assert workspace.status_code == 201, workspace.text
    identifier = workspace.json()["id"]
    target = f"/api/v1/workspaces/{identifier}/configuration"
    current = await client.get(target)
    assert current.status_code == 200, current.text
    assert_design_schema("EffectiveConfiguration", current.json())
    assert current.json()["effective"]["model_ref"] == "user/model"
    response = await client.patch(
        target,
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "workspace-settings"},
        json={
            "memory": {"retrieval_enabled": False},
            "model_ref": "project/model",
            "default_agent": "ultrabuild",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["effective"]["memory"]["top_k"] == 7
    assert response.json()["effective"]["memory"]["retrieval_enabled"] is False
    assert response.json()["effective"]["model_ref"] == "project/model"
    layers = response.json()["source_layers"]
    assert [item["scope"] for item in layers] == ["builtin", "user_zeek", "workspace_zeek"]
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["settings"]["permissions"] == {
        "max_level": "workspace_readonly"
    }
    assert (await client.get("/api/v1/service/settings")).json()[
        "default_model_ref"
    ] == "user/model"
    assert (await client.get(f"/api/v1/workspaces/{identifier}")).json()[
        "configuration_version"
    ] == response.json()["version"]
    forbidden = await client.patch(
        target,
        headers={"If-Match": response.headers["ETag"], "Idempotency-Key": "embedding"},
        json={"memory": {"embedding_provider_ref": "project-provider"}},
    )
    assert forbidden.status_code == 422
    created = await seed_session(
        client,
        headers={"Idempotency-Key": "inherited-agent"},
        json={"workspace_id": identifier, "execution_mode": "trusted_local", "mode": None},
    )
    assert created.status_code == 201, created.text
    assert created.json()["mode"] == "ultrabuild"
    explicit = await seed_session(
        client,
        headers={"Idempotency-Key": "explicit-agent"},
        json={"workspace_id": identifier, "execution_mode": "trusted_local", "mode": "deepbuild"},
    )
    assert explicit.status_code == 201, explicit.text
    assert explicit.json()["mode"] == "deepbuild"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"memory": None},
        {"allowed_origins": ["https://remote.example"]},
        {"limits": {"hard_budget": 10}},
        {"limits": {"run_active_seconds": 3600}},
    ],
)
async def test_settings_reject_invalid_or_unsupported_fields(client, body):
    response = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": '"1"', "Idempotency-Key": "invalid"},
        json=body,
    )
    assert response.status_code == 422, response.text


async def test_settings_recover_source_write_before_business_commit(client, app, monkeypatch):
    original = app.state.settings_service.finalize

    async def interrupted(transaction, payload):
        raise RuntimeError("Simulated exit before settings finalization")

    current = await client.get("/api/v1/service/settings")
    body = {"memory": {"retrieval_enabled": False}}
    headers = {"If-Match": current.headers["ETag"], "Idempotency-Key": "recover-settings"}
    monkeypatch.setattr(app.state.settings_service, "finalize", interrupted)
    with pytest.raises(RuntimeError, match="Simulated exit"):
        await client.patch("/api/v1/service/settings", headers=headers, json=body)
    monkeypatch.setattr(app.state.settings_service, "finalize", original)
    recovered = await client.get("/api/v1/service/settings")
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["memory"]["retrieval_enabled"] is False
    assert recovered.json()["version"] == current.json()["version"] + 1
    replay = await client.patch("/api/v1/service/settings", headers=headers, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json() == recovered.json()


async def test_external_file_change_invalidates_settings_etag(client, app):
    first = await client.get("/api/v1/service/settings")
    path = app.state.settings_service.running.data_dir / "config.yaml"
    path.write_text(json.dumps({"settings": {"search": {"enabled": False}}}), encoding="utf-8")
    response = await client.patch(
        "/api/v1/service/settings",
        headers={"If-Match": first.headers["ETag"], "Idempotency-Key": "external"},
        json={"memory": {"retrieval_enabled": False}},
    )
    assert response.status_code == 412, response.text
    current = await client.get("/api/v1/service/settings")
    assert current.json()["search"]["enabled"] is False
    assert current.json()["memory"]["retrieval_enabled"] is True


async def test_saved_local_origins_apply_when_service_restarts(tmp_path):
    initial_app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with (
        initial_app.router.lifespan_context(initial_app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(initial_app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        initial = await client.get("/api/v1/service/settings")
        changed = await client.patch(
            "/api/v1/service/settings",
            headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "origin"},
            json={"allowed_origins": ["http://localhost:9000"]},
        )
        assert changed.status_code == 200, changed.text
        assert "allowed_origins" in changed.json()["diagnostics"][0]["details"]["sections"]
        denied = await client.get(
            "/api/v1/service/settings", headers={"Origin": "http://localhost:9000"}
        )
        assert denied.status_code == 403
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        response = await client.get(
            "/api/v1/service/settings", headers={"Origin": "http://localhost:9000"}
        )
        assert response.status_code == 200, response.text
        assert response.headers["access-control-allow-origin"] == "http://localhost:9000"
        assert response.json()["diagnostics"] == []


async def test_invalid_file_origins_cannot_bypass_startup_validation(tmp_path):
    (tmp_path / "config.yaml").write_text(
        json.dumps({"settings": {"allowed_origins": ["https://remote.example"]}}), encoding="utf-8"
    )
    invalid = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    with pytest.raises(ServiceError) as error:
        async with invalid.router.lifespan_context(invalid):
            pytest.fail("An invalid origin must prevent startup")
    assert error.value.status_code == 422


async def test_unavailable_workspace_write_does_not_block_service_settings(
    client, app, tmp_path, monkeypatch
):
    root = tmp_path / "unavailable-project"
    root.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            headers={"Idempotency-Key": "unavailable"},
            json={"root_path": str(root)},
        )
    ).json()
    target = f"/api/v1/workspaces/{workspace['id']}/configuration"
    current = await client.get(target)
    original = app.state.settings_service.mutations.apply

    async def unavailable(identifier, finalize):
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The workspace volume is unavailable.", 503
        )

    monkeypatch.setattr(app.state.settings_service.mutations, "apply", unavailable)
    response = await client.patch(
        target,
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "pending-project"},
        json={"default_agent": "ultrabuild"},
    )
    assert response.status_code == 503, response.text
    await app.state.settings_service.recover()
    global_settings = await client.get("/api/v1/service/settings")
    assert global_settings.status_code == 200, global_settings.text
    assert global_settings.json()["diagnostics"][0]["code"] == "settings_recovery_required"
    monkeypatch.setattr(app.state.settings_service.mutations, "apply", original)
    recovered = await client.get(target)
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["effective"]["default_agent"] == "ultrabuild"
    assert (await client.get("/api/v1/service/settings")).json()["diagnostics"] == []
