"""Provider APIs keep source files, versions, activations, and replay results consistent."""

import asyncio
import json

import httpx
import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.integration.test_models import binding
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.policy import ModelTargetPolicy
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def provider_service(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path / "data"), start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8765",
        ) as client:
            yield app, client


def definition(name="test"):
    result = binding("openai_chat").provider.model_dump(mode="json")
    result["name"] = name
    return result


async def create(client, key="create", name="test", **options):
    body = {
        "write_scope": {"scope": "user"},
        "enabled": True,
        "definition": definition(name),
        **options,
    }
    return await client.post("/api/v1/providers", json=body, headers={"Idempotency-Key": key})


async def resolve(app, reference="test/test-model", workspace_id=None):
    return await ModelResolver(app.state.connections.business, app.state.settings).resolve(
        workspace_id=workspace_id, turn_model=reference, turn_model_present=True, session_model=None
    )


async def test_create_persists_the_provider_and_replays_the_original_result(provider_service):
    app, client = provider_service
    response = await create(client)
    assert response.status_code == 201, response.text
    assert_design_schema("Provider", response.json())
    repeated = await create(client)
    assert repeated.json() == response.json()
    stored = yaml.safe_load(
        (app.state.settings.data_dir / "config.yaml").read_text(encoding="utf-8")
    )
    assert list(stored["providers"]) == ["test"]
    assert stored["providers"]["test"]["definition"] == definition()
    fetched = await client.get(response.headers["Location"])
    assert fetched.json() == response.json()
    assert fetched.headers["ETag"] == response.headers["ETag"]


async def test_agent_model_reference_protects_its_provider_definition(provider_service):
    _, client = provider_service
    provider = await create(client)
    agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "consumer"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "consumer",
                "type": "main",
                "description": "Consumer",
                "system_prompt": "Use the model.",
                "model_ref": "test/test-model",
            },
        },
    )
    assert agent.status_code == 201, agent.text
    blocked = await client.delete(
        provider.headers["Location"], headers={"If-Match": provider.headers["ETag"]}
    )
    assert blocked.status_code == 409, blocked.text
    assert "agent:" + agent.json()["id"] in blocked.json()["error"]["details"]["dependencies"]
    cleared = await client.patch(
        agent.headers["Location"],
        headers={"If-Match": agent.headers["ETag"]},
        json={"definition": {**agent.json()["definition"], "model_ref": None}},
    )
    assert cleared.status_code == 200
    assert (
        await client.delete(
            provider.headers["Location"], headers={"If-Match": provider.headers["ETag"]}
        )
    ).status_code == 204


async def test_provider_patch_replaces_profiles_and_checks_the_resource_version(provider_service):
    _, client = provider_service
    created = await create(client)
    changed = definition()
    changed["model_profiles"] = []
    response = await client.patch(
        created.headers["Location"],
        json={"definition": changed},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["definition"]["model_profiles"] == []
    assert response.json()["version"] == 2
    stale = await client.patch(
        created.headers["Location"],
        json={"enabled": False},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert stale.status_code == 412


async def test_external_source_edit_changes_the_etag_before_an_api_patch(provider_service):
    app, client = provider_service
    created = await create(client)
    path = app.state.settings.data_dir / "config.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["providers"]["test"]["enabled"] = False
    path.write_text(json.dumps(document), encoding="utf-8")
    response = await client.patch(
        created.headers["Location"],
        json={"enabled": True},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert response.status_code == 412
    resource = (await client.get(created.headers["Location"])).json()
    assert resource["version"] == 2
    assert resource["enabled"] is False


async def test_deletion_preserves_the_original_creation_replay(provider_service):
    _, client = provider_service
    created = await create(client)
    response = await client.delete(
        created.headers["Location"], headers={"If-Match": created.headers["ETag"]}
    )
    assert response.status_code == 204, response.text
    assert (await client.get(created.headers["Location"])).status_code == 404
    assert (await create(client)).json() == created.json()
    assert (await client.get("/api/v1/providers")).json()["items"] == []


async def test_current_session_reference_prevents_provider_deletion(provider_service):
    _, client = provider_service
    created = await create(client)
    session = await seed_session(
        client,
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
            "model_ref": "test/test-model",
        },
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201
    response = await client.delete(
        created.headers["Location"], headers={"If-Match": created.headers["ETag"]}
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"]["dependencies"] == [
        "session:" + session.json()["id"]
    ]
    assert (await client.get(created.headers["Location"])).json()["enabled"] is True


async def test_frozen_provider_pagination_survives_live_deletion(provider_service):
    _, client = provider_service
    await create(client, "a", "a")
    second = await create(client, "b", "b")
    first_page = (await client.get("/api/v1/providers?limit=1")).json()
    assert_design_schema("ProviderPage", first_page)
    assert first_page["items"][0]["definition"]["name"] == "a"
    assert (
        await client.delete(
            second.headers["Location"], headers={"If-Match": second.headers["ETag"]}
        )
    ).status_code == 204
    next_page = (
        await client.get("/api/v1/providers", params={"cursor": first_page["next_cursor"]})
    ).json()
    assert next_page["items"][0]["definition"]["name"] == "b"
    assert (await client.get("/api/v1/providers")).json()["items"][0]["definition"]["name"] == "a"


async def test_declared_models_are_read_without_remote_discovery(provider_service):
    _, client = provider_service
    created = await create(client)
    response = await client.get(created.headers["Location"] + "/models")
    assert response.status_code == 200
    assert_design_schema("ModelPage", response.json())
    assert response.json()["items"] == definition()["model_profiles"]


async def test_missing_credential_is_reported_without_hiding_the_provider(provider_service):
    _, client = provider_service
    configured = definition()
    configured["credential_ref"] = "missing"
    response = await create(client, definition=configured)
    assert response.status_code == 201
    assert response.json()["diagnostics"][0]["code"] == "credential_unavailable"
    assert "provider settings" in response.json()["diagnostics"][0]["message"]


async def test_database_publication_failure_recovers_the_creation_and_its_idempotency(
    provider_service, monkeypatch
):
    app, client = provider_service
    service = app.state.providers
    original = service._finalize
    failed = False

    async def fail_once(transaction, payload):
        nonlocal failed
        result = await original(transaction, payload)
        if not failed:
            failed = True
            raise RuntimeError("Injected commit failure")
        return result

    monkeypatch.setattr(service, "_finalize", fail_once)
    assert (await create(client)).status_code == 500
    recovered = await create(client)
    assert recovered.status_code == 201, recovered.text
    assert (await create(client)).json() == recovered.json()
    assert len((await client.get("/api/v1/providers")).json()["items"]) == 1


async def test_concurrent_provider_creations_preserve_both_source_entries(provider_service):
    _, client = provider_service
    results = await asyncio.gather(create(client, "one", "one"), create(client, "two", "two"))
    assert [result.status_code for result in results] == [201, 201]
    assert {
        item["definition"]["name"]
        for item in (await client.get("/api/v1/providers")).json()["items"]
    } == {"one", "two"}


async def test_profile_removal_does_not_invalidate_an_admitted_model_configuration(
    provider_service,
):
    app, client = provider_service
    created = await create(client)
    selected = await resolve(app)
    changed = definition()
    changed["model_profiles"] = []
    response = await client.patch(
        created.headers["Location"],
        json={"definition": changed},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert response.status_code == 200
    await ModelTargetPolicy(app.state.connections.business, app.state.settings).authorize(selected)
    assert selected.profile.name == "test-model"


async def test_provider_resource_id_is_a_valid_model_reference(provider_service):
    app, client = provider_service
    created = await create(client)
    selected = await resolve(app, created.json()["id"] + "/test-model")
    assert selected.provider.name == "test"


async def register_workspace(client, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    response = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert response.status_code == 201, response.text
    return root, response.json()["id"]


async def test_workspace_file_requires_explicit_activation_and_rechecks_external_targets(
    provider_service, tmp_path
):
    app, client = provider_service
    root, workspace_id = await register_workspace(client, tmp_path)
    (root / ".zeek").mkdir()
    path = root / ".zeek" / "config.yaml"
    path.write_text(
        json.dumps({"providers": {"test": {"enabled": True, "definition": definition()}}}),
        encoding="utf-8",
    )
    listed = (await client.get("/api/v1/providers", params={"workspace_id": workspace_id})).json()[
        "items"
    ][0]
    assert listed["enabled"] is False
    assert listed["diagnostics"][0]["code"] == "activation_required"
    selected = await resolve(app, workspace_id=workspace_id)
    policy = ModelTargetPolicy(app.state.connections.business, app.state.settings)
    with pytest.raises(ServiceError) as failure:
        await policy.authorize(selected)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    activated = await client.patch(
        "/api/v1/providers/" + listed["id"],
        json={"enabled": True},
        headers={"If-Match": f'"{listed["version"]}"'},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["enabled"] is True
    await policy.authorize(selected)
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["providers"]["test"]["definition"]["base_url"] = "https://changed.example/v1"
    path.write_text(json.dumps(document), encoding="utf-8")
    new_selection = await resolve(app, workspace_id=workspace_id)
    with pytest.raises(ServiceError) as failure:
        await policy.authorize(new_selection)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
    assert (await client.get("/api/v1/providers/" + listed["id"])).json()["enabled"] is False


async def test_enabled_workspace_provider_created_via_api_can_execute(provider_service, tmp_path):
    app, client = provider_service
    root, workspace_id = await register_workspace(client, tmp_path)
    created = await create(client, write_scope={"scope": "workspace", "workspace_id": workspace_id})
    assert created.status_code == 201, created.text
    selected = await resolve(app, created.json()["id"] + "/test-model", workspace_id)
    await ModelTargetPolicy(app.state.connections.business, app.state.settings).authorize(selected)
    assert (root / ".zeek" / "config.yaml").is_file()
    assert (await client.get("/api/v1/providers")).json()["items"] == []


async def test_later_workspace_override_does_not_redirect_an_admitted_user_provider(
    provider_service, tmp_path
):
    app, client = provider_service
    await create(client)
    _, workspace_id = await register_workspace(client, tmp_path)
    selected = await resolve(app, workspace_id=workspace_id)
    overridden = definition()
    overridden["base_url"] = "https://workspace.example/v1"
    created = await create(
        client,
        "workspace-provider",
        definition=overridden,
        write_scope={"scope": "workspace", "workspace_id": workspace_id},
    )
    assert created.status_code == 201
    await ModelTargetPolicy(app.state.connections.business, app.state.settings).authorize(selected)
    listed = (await client.get("/api/v1/providers", params={"workspace_id": workspace_id})).json()
    assert [item["source"]["scope"] for item in listed["items"]] == ["workspace_zeek"]
    assert selected.provider.base_url == definition()["base_url"]


async def test_rename_preserves_a_discovered_providers_stable_identity(provider_service):
    app, client = provider_service
    path = app.state.settings.data_dir / "config.yaml"
    path.write_text(
        json.dumps({"providers": {"test": {"enabled": True, "definition": definition()}}}),
        encoding="utf-8",
    )
    discovered = (await client.get("/api/v1/providers")).json()["items"][0]
    renamed = await client.patch(
        "/api/v1/providers/" + discovered["id"],
        json={"definition": definition("renamed")},
        headers={"If-Match": f'"{discovered["version"]}"'},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["id"] == discovered["id"]
    selected = await resolve(app, discovered["id"] + "/test-model")
    assert selected.provider.name == "renamed"


async def test_unfinished_source_write_is_not_published_by_a_catalog_read(
    provider_service, monkeypatch
):
    app, client = provider_service

    async def unavailable(transaction, payload):
        raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Injected projection outage.", 503)

    monkeypatch.setattr(app.state.providers, "_finalize", unavailable)
    assert (await create(client)).status_code == 503
    listing = await client.get("/api/v1/providers")
    assert listing.status_code == 503
    selected = await resolve(app)
    with pytest.raises(ServiceError) as failure:
        await ModelTargetPolicy(app.state.connections.business, app.state.settings).authorize(
            selected
        )
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    health = (await client.get("/api/v1/health")).json()
    assert health["status"] == "degraded"
    assert health["diagnostics"][0]["code"] == "configuration_recovery_required"


async def test_external_edit_between_version_check_and_write_preparation_is_preserved(
    provider_service, monkeypatch
):
    app, client = provider_service
    created = await create(client)
    catalog = app.state.providers.catalog
    original = catalog.read
    reads = 0

    async def edit_before_revision(scope_id):
        nonlocal reads
        reads += 1
        if reads == 2:
            path = app.state.settings.data_dir / "config.yaml"
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
            document["providers"]["test"]["definition"]["base_url"] = "https://external.example/v1"
            path.write_text(json.dumps(document), encoding="utf-8")
        return await original(scope_id)

    monkeypatch.setattr(catalog, "read", edit_before_revision)
    response = await client.patch(
        created.headers["Location"],
        json={"enabled": False},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert response.status_code == 412, response.text
    stored = yaml.safe_load(
        (app.state.settings.data_dir / "config.yaml").read_text(encoding="utf-8")
    )
    assert stored["providers"]["test"]["definition"]["base_url"] == "https://external.example/v1"
    assert stored["providers"]["test"]["enabled"] is True
