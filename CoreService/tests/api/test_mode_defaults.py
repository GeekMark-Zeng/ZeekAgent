"""New conversations default to DeepBuild while explicit choices remain authoritative."""

import pytest

from tests.api.test_settings import app as app
from tests.api.test_settings import client as client
from zeekagent.application.resources import ResourceService
from zeekagent.configuration.runtime import RunConfigurationResolver
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import TurnCreate


async def test_internal_session_without_a_mode_defaults_to_deepbuild(app):
    resources = ResourceService(app.state.connections.business)
    session = await resources.prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    assert session.mode == "deepbuild"


async def test_default_build_reaches_model_validation_without_requiring_mode_selection(app):
    session = await ResourceService(app.state.connections.business).prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    resolver = RunConfigurationResolver(app.state.connections.business, app.state.settings)
    with pytest.raises(ServiceError) as failure:
        await resolver.prepare(
            session,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement a game"}]}),
        )
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert failure.value.details["configuration_required"] == "model_ref"


async def test_remembered_mode_is_inherited_without_overwriting_explicit_build(client, app):
    initial = await client.get("/api/v1/service/settings")
    assert initial.json()["default_agent"] == "deepbuild"
    changed = await client.patch(
        "/api/v1/service/settings",
        json={"default_agent": "ultrabuild"},
        headers={"If-Match": initial.headers["ETag"], "Idempotency-Key": "remember-mode"},
    )
    assert changed.status_code == 200, changed.text
    assert (await client.get("/api/v1/service/settings")).json()["default_agent"] == "ultrabuild"
    resources = ResourceService(
        app.state.connections.business, default_mode=app.state.settings_service.default_agent
    )
    inherited = await resources.prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    explicit = await resources.prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local", mode="deepbuild")
    )
    assert inherited.mode == "ultrabuild"
    assert explicit.mode == "deepbuild"


async def test_clearing_service_default_restores_deepbuild_without_changing_existing_session(
    client, app
):
    resources = ResourceService(
        app.state.connections.business, default_mode=app.state.settings_service.default_agent
    )
    current = await client.get("/api/v1/service/settings")
    changed = await client.patch(
        "/api/v1/service/settings",
        json={"default_agent": "ultrabuild"},
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "set-default"},
    )
    assert changed.status_code == 200, changed.text
    session = await resources.create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), "existing"
    )

    reset = await client.patch(
        "/api/v1/service/settings",
        json={"default_agent": None},
        headers={"If-Match": changed.headers["ETag"], "Idempotency-Key": "reset-default"},
    )

    assert reset.status_code == 200, reset.text
    assert reset.json()["default_agent"] == "deepbuild"
    assert (await client.get("/api/v1/service/settings")).json()["default_agent"] == "deepbuild"
    inherited = await resources.prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    assert inherited.mode == "deepbuild"
    assert (await resources.get_session(session.body["id"])).mode == "ultrabuild"


async def test_workspace_explicit_default_takes_precedence_over_remembered_mode(
    client, app, tmp_path
):
    current = await client.get("/api/v1/service/settings")
    changed = await client.patch(
        "/api/v1/service/settings",
        json={"default_agent": "ultrabuild"},
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": "global-mode"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["default_agent"] == "ultrabuild"
    root = tmp_path / "project"
    (root / ".zeek").mkdir(parents=True)
    (root / ".zeek" / "config.yaml").write_text(
        "settings:\n  default_agent: deepbuild\n", encoding="utf-8"
    )
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "mode-workspace"},
    )
    assert workspace.status_code == 201, workspace.text
    configuration = await client.get(f"/api/v1/workspaces/{workspace.json()['id']}/configuration")
    assert configuration.status_code == 200, configuration.text
    assert configuration.json()["effective"]["default_agent"] == "deepbuild"
    resources = ResourceService(
        app.state.connections.business, default_mode=app.state.settings_service.default_agent
    )
    session = await resources.prepare_session(
        SessionCreate(workspace_id=workspace.json()["id"], execution_mode="trusted_local")
    )
    assert session.mode == "deepbuild"
    outside = await resources.prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    assert outside.mode == "ultrabuild"
