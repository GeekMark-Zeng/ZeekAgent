"""Azure configuration, activation, probes, and execution share the reviewed API contract."""

import json

import httpx
import httpx2
import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import Probe, wait_job
from tests.api.test_providers import create, register_workspace, resolve
from tests.api.test_providers import provider_service as provider_service
from tests.api.test_run_execution import create_turn, wait_status
from tests.integration.test_azure_models import azure_definition
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.bootstrap import create_app


async def test_azure_definition_roundtrips_and_lists_declared_deployments(provider_service):
    app, client = provider_service
    value = azure_definition()
    created = await create(client, definition=value)
    assert created.status_code == 201, created.text
    assert_design_schema("Provider", created.json())
    assert (await client.get(created.headers["Location"])).json()["definition"] == value
    models = (await client.get(created.headers["Location"] + "/models")).json()
    assert models["items"][0]["name"] == "test-model"
    selected = await resolve(app)
    assert selected.provider.azure_openai.api_version == "2024-10-21"


@pytest.mark.parametrize(
    "changes",
    [
        {"azure_openai": None},
        {"azure_openai": {}},
        {"azure_openai": {"api_version": "latest"}},
        {"azure_openai": {"api_version": "2024-02-30"}},
        {"azure_openai": {"api_version": "2024-10-21&extra=true"}},
        {"azure_openai": {"api_version": "2024-10-21", "tenant_id": "unexpected"}},
        {"integration_id": "chatopenai"},
        {"integration_id": None},
        {"protocol": "openai_responses"},
    ],
)
async def test_azure_invalid_configuration_is_rejected_without_writing(provider_service, changes):
    app, client = provider_service
    value = azure_definition() | changes
    response = await create(client, definition=value)
    assert response.status_code == 422, response.text
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert not (app.state.settings.data_dir / "config.yaml").exists()


@pytest.mark.parametrize("name", ["..", "../other", "a/b", "a%2fb", "a?b", "a#b", "a b"])
async def test_azure_deployment_must_be_a_literal_path_segment(provider_service, name):
    _, client = provider_service
    value = azure_definition()
    value["model_profiles"][0]["name"] = name
    response = await create(client, definition=value)
    assert response.status_code == 422, response.text


async def test_azure_options_are_required_and_preview_versions_are_explicit(provider_service):
    _, client = provider_service
    value = azure_definition()
    del value["azure_openai"]
    assert (await create(client, definition=value)).status_code == 422
    value["azure_openai"] = {"api_version": "2025-01-01-preview"}
    created = await create(client, definition=value, key="preview")
    assert created.status_code == 201, created.text
    assert_design_schema("Provider", created.json())


async def test_azure_version_change_requires_reactivation_and_rejects_old_binding(
    provider_service, tmp_path
):
    app, client = provider_service
    root, workspace_id = await register_workspace(client, tmp_path)
    created = await create(
        client,
        definition=azure_definition(),
        write_scope={"scope": "workspace", "workspace_id": workspace_id},
    )
    assert created.status_code == 201, created.text
    selected = await resolve(app, workspace_id=workspace_id)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    await policy.authorize(selected)
    path = root / ".zeek/config.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["providers"]["test"]["definition"]["azure_openai"]["api_version"] = (
        "2025-01-01-preview"
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    changed = (await client.get(created.headers["Location"])).json()
    assert changed["enabled"] is False
    assert changed["diagnostics"][0]["code"] == "activation_required"
    updated = await resolve(app, workspace_id=workspace_id)
    for frozen in [selected, updated]:
        with pytest.raises(ServiceError) as error:
            await policy.authorize(frozen)
        assert error.value.code == ErrorCode.PERMISSION_DENIED
    enabled = await client.patch(
        created.headers["Location"],
        json={"enabled": True},
        headers={"If-Match": f'"{changed["version"]}"'},
    )
    assert enabled.status_code == 200, enabled.text
    await policy.authorize(updated)
    with pytest.raises(ServiceError) as error:
        await policy.authorize(selected)
    assert error.value.code == ErrorCode.PERMISSION_DENIED


async def test_azure_probe_and_run_use_the_same_deployment_and_context_binding(tmp_path):
    sent = []
    native_probe = Probe("openai_chat")

    async def respond(request):
        sent.append(request)
        return await native_probe.respond(request)

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            created = await create(client, definition=azure_definition())
            assert created.status_code == 201, created.text
            probe = await client.post(
                created.headers["Location"] + "/tests",
                json={},
                headers={"Idempotency-Key": "probe"},
            )
            assert probe.status_code == 202, probe.text
            job = await wait_job(client, probe.json()["job_id"])
            assert job["status"] == "succeeded" and job["result"]["valid"] is True
            session = await seed_session(
                client,
                json={"workspace_id": None, "execution_mode": "trusted_local"},
                headers={"Idempotency-Key": "session"},
            )
            assert session.status_code == 201, session.text
            accepted = await create_turn(
                client, session.json()["id"], "turn", model_ref="test/test-model"
            )
            assert accepted.status_code == 202, accepted.text
            run = await wait_status(client, accepted.json()["run_id"], {"succeeded", "failed"})
            assert run["status"] == "succeeded", run
            context = await client.get(f"/api/v1/sessions/{session.json()['id']}/context")
            assert context.status_code == 200, context.text
            assert "test/test-model" in context.text
            assert len(sent) == 5
            assert all(
                request.url.path.endswith("/deployments/test-model/chat/completions")
                for request in sent
            )
            assert all(request.url.params["api-version"] == "2024-10-21" for request in sent)
            discovery = await client.post(
                created.headers["Location"] + "/models/discover",
                json={},
                headers={"Idempotency-Key": "azure-discovery"},
            )
            assert discovery.status_code == 422, discovery.text
            assert discovery.json()["error"]["code"] == "model_capability_unsupported"
            assert "job_id" not in discovery.json()
            assert len(sent) == 5
