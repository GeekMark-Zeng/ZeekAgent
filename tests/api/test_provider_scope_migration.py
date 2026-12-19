"""Scope moves preserve references, secret boundaries, and recoverable configuration writes."""

import httpx
import pytest
import yaml

from tests.api.test_providers import definition
from tests.persistence.test_credentials import MemoryVault
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.runtime.execution.internal.application import (
    provider_scope_migration,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import TurnCreate
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def migration_service(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path / "data"), start_executor=False)
    async with app.router.lifespan_context(app):
        app.state.credentials.vault = MemoryVault()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8765",
        ) as client:
            root = tmp_path / "project"
            root.mkdir()
            workspace = await client.post(
                "/api/v1/workspaces",
                json={"root_path": str(root), "name": "Project"},
                headers={"Idempotency-Key": "workspace"},
            )
            assert workspace.status_code == 201, workspace.text
            yield app, client, workspace.json()["id"], root


async def make_provider(client, scope, key="source", credential=None):
    value = definition("AIHubMix")
    value["credential_ref"] = credential
    response = await client.post(
        "/api/v1/providers",
        json={"definition": value, "write_scope": scope, "enabled": True},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response


async def preview(client, provider, target):
    response = await client.post(
        "/api/v1/providers/" + provider.json()["id"] + "/scope-preview",
        json={"write_scope": target},
        headers={"If-Match": provider.headers["ETag"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def migrate(client, provider, target, plan, key="move", copy_credentials=False):
    return await client.post(
        "/api/v1/providers/" + provider.json()["id"] + "/scope",
        json={
            "write_scope": target,
            "preview_digest": plan["digest"],
            "copy_credentials": copy_credentials,
        },
        headers={"If-Match": provider.headers["ETag"], "Idempotency-Key": key},
    )


async def test_workspace_provider_moves_to_user_with_scoped_secret_and_session(migration_service):
    app, client, workspace, root = migration_service
    project = {"scope": "workspace", "workspace_id": workspace}
    credential = await client.post(
        "/api/v1/credentials",
        json={
            "source": "system_keyring",
            "kind": "provider_api_key",
            "write_scope": project,
            "secret": "migration-secret",
        },
        headers={"Idempotency-Key": "credential"},
    )
    assert credential.status_code == 201, credential.text
    source_key = credential.json()["id"]
    source = await make_provider(client, project, credential=source_key)
    reference = source.json()["id"] + "/test-model"
    session = await seed_session(
        client,
        json={"workspace_id": workspace, "execution_mode": "trusted_local", "model_ref": reference},
        headers={"Idempotency-Key": "session"},
    )
    user = {"scope": "user"}
    plan = await preview(client, source, user)
    assert plan["blockers"] == []
    assert plan["credential_copies"] == [source_key]
    assert plan["session_ids"] == [session.json()["id"]]
    assert "migration-secret" not in str(plan)
    consent = await migrate(client, source, user, plan)
    assert consent.status_code == 422, consent.text
    moved = await migrate(client, source, user, plan, copy_credentials=True)
    assert moved.status_code == 200, moved.text
    result = moved.json()
    target = result["provider"]
    assert target["source"]["scope"] == "user_zeek"
    assert target["enabled"] is True
    assert "migration-secret" not in moved.text
    target_key = target["definition"]["credential_ref"]
    assert target_key != source_key
    assert (
        await app.state.credentials.resolve(target_key, kind="provider_api_key", workspace_id=None)
        == "migration-secret"
    )
    with pytest.raises(ServiceError):
        await app.state.credentials.resolve(source_key, kind="provider_api_key", workspace_id=None)
    assert (
        await app.state.credentials.resolve(
            source_key, kind="provider_api_key", workspace_id=workspace
        )
        == "migration-secret"
    )
    saved = (await client.get(session.headers["Location"])).json()
    assert saved["model_ref"] == target["id"] + "/test-model"
    assert saved["permission_level"] == session.json()["permission_level"]
    assert "AIHubMix" not in yaml.safe_load((root / ".zeek/config.yaml").read_text())["providers"]
    listed = (await client.get("/api/v1/providers")).json()["items"]
    assert [item["id"] for item in listed] == [target["id"]]
    repeated = await migrate(client, source, user, plan, copy_credentials=True)
    assert repeated.json() == result
    assert (await client.get(session.headers["Location"])).json()["version"] == saved["version"]


async def test_user_provider_can_move_to_a_project_and_back_without_replaying_changes(
    migration_service,
):
    _, client, workspace, root = migration_service
    source = await make_provider(client, {"scope": "user"})
    project = {"scope": "workspace", "workspace_id": workspace}
    plan = await preview(client, source, project)
    moved = await migrate(client, source, project, plan)
    assert moved.status_code == 200, moved.text
    target = moved.json()["provider"]
    assert target["source"]["scope_id"] == workspace
    assert (await client.get("/api/v1/providers")).json()["items"] == []
    assert yaml.safe_load((root / ".zeek/config.yaml").read_text())["providers"]["AIHubMix"]
    fetched = await client.get("/api/v1/providers/" + target["id"])
    back_plan = await preview(client, fetched, {"scope": "user"})
    back = await migrate(client, fetched, {"scope": "user"}, back_plan, key="back")
    assert back.status_code == 200, back.text
    assert back.json()["provider"]["id"] == source.json()["id"]


async def test_migration_does_not_activate_an_externally_changed_project_provider(
    migration_service,
):
    _, client, workspace, root = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    path = root / ".zeek/config.yaml"
    document = yaml.safe_load(path.read_text())
    document["providers"]["AIHubMix"]["definition"]["base_url"] = "https://changed.example/v1"
    path.write_text(yaml.safe_dump(document))
    source = await client.get(source.headers["Location"])
    assert source.status_code == 200, source.text
    assert source.json()["enabled"] is False
    plan = await preview(client, source, {"scope": "user"})
    moved = await migrate(client, source, {"scope": "user"}, plan)
    assert moved.status_code == 200, moved.text
    assert moved.json()["provider"]["enabled"] is False


async def test_narrowing_a_provider_copies_its_key_without_narrowing_shared_credentials(
    migration_service,
):
    app, client, workspace, _ = migration_service
    secret = await client.post(
        "/api/v1/credentials",
        json={
            "source": "system_keyring",
            "kind": "provider_api_key",
            "write_scope": {"scope": "user"},
            "secret": "shared-user-secret",
        },
        headers={"Idempotency-Key": "shared-key"},
    )
    assert secret.status_code == 201, secret.text
    original = secret.json()["id"]
    source = await make_provider(client, {"scope": "user"}, credential=original)
    target = {"scope": "workspace", "workspace_id": workspace}
    plan = await preview(client, source, target)
    moved = await migrate(client, source, target, plan, copy_credentials=True)
    assert moved.status_code == 200, moved.text
    copy = moved.json()["provider"]["definition"]["credential_ref"]
    assert copy != original
    assert (
        await app.state.credentials.resolve(original, kind="provider_api_key", workspace_id=None)
        == "shared-user-secret"
    )
    assert (
        await app.state.credentials.resolve(copy, kind="provider_api_key", workspace_id=workspace)
        == "shared-user-secret"
    )
    with pytest.raises(ServiceError):
        await app.state.credentials.resolve(copy, kind="provider_api_key", workspace_id=None)


async def test_same_name_at_destination_blocks_without_changing_either_source(migration_service):
    _, client, workspace, root = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    user = await make_provider(client, {"scope": "user"}, key="user")
    before = (root / ".zeek/config.yaml").read_bytes()
    plan = await preview(client, source, {"scope": "user"})
    assert "target_name_conflict" in plan["blockers"]
    denied = await migrate(client, source, {"scope": "user"}, plan)
    assert denied.status_code == 409, denied.text
    assert (root / ".zeek/config.yaml").read_bytes() == before
    assert (await client.get(user.headers["Location"])).json() == user.json()


async def test_move_rejects_configuration_changes_after_preview(migration_service):
    app, client, workspace, _ = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    plan = await preview(client, source, {"scope": "user"})
    path = app.state.settings.data_dir / "config.yaml"
    document = yaml.safe_load(path.read_text()) if path.exists() else {}
    document.setdefault("settings", {})["default_model_ref"] = "future/model"
    path.write_text(yaml.safe_dump(document))
    denied = await migrate(client, source, {"scope": "user"}, plan)
    assert denied.status_code == 412, denied.text
    assert (await client.get(source.headers["Location"])).status_code == 200
    assert yaml.safe_load(path.read_text())["settings"]["default_model_ref"] == "future/model"


async def test_global_default_blocks_narrowing_to_a_project(migration_service):
    _, client, workspace, _ = migration_service
    source = await make_provider(client, {"scope": "user"})
    settings = await client.get("/api/v1/service/settings")
    await client.patch(
        "/api/v1/service/settings",
        json={"default_model_ref": source.json()["id"] + "/test-model"},
        headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "default"},
    )
    project = {"scope": "workspace", "workspace_id": workspace}
    plan = await preview(client, source, project)
    assert "configuration:user" in plan["blockers"]
    denied = await migrate(client, source, project, plan)
    assert denied.status_code == 409, denied.text


@pytest.mark.parametrize("paused", [False, True])
async def test_queued_or_paused_work_blocks_provider_scope_changes(migration_service, paused):
    app, client, workspace, _ = migration_service
    project = {"scope": "workspace", "workspace_id": workspace}
    source = await make_provider(client, {"scope": "user"} if paused else project)
    session = await seed_session(
        client,
        json={
            "workspace_id": None if paused else workspace,
            "execution_mode": "trusted_local",
            "model_ref": source.json()["id"] + "/test-model",
        },
        headers={"Idempotency-Key": "session"},
    )
    run = await app.state.runs.create_turn(
        session.json()["id"],
        TurnCreate.model_validate(
            {"input": {"content_blocks": [{"type": "text", "text": "Inspect the project."}]}}
        ),
        "turn",
    )
    if paused:
        current = await app.state.runs.claim("test-worker")
        assert current is not None
        await app.state.runs.set_waiting(current.id, current.generation, "paused", "Test pause")
    target = project if paused else {"scope": "user"}
    plan = await preview(client, source, target)
    assert "run:" + run.body["run_id"] in plan["blockers"]
    denied = await migrate(client, source, target, plan)
    assert denied.status_code == 409, denied.text


async def test_interrupted_file_batch_resumes_without_rewriting_a_completed_file(
    migration_service, monkeypatch
):
    app, client, workspace, _ = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    plan = await preview(client, source, {"scope": "user"})
    replace = provider_scope_migration.replace_configuration
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Injected file failure")
        return replace(*args, **kwargs)

    monkeypatch.setattr(provider_scope_migration, "replace_configuration", fail_second)
    failed = await migrate(client, source, {"scope": "user"}, plan)
    assert failed.status_code == 503, failed.text
    target = app.state.settings.data_dir / "config.yaml"
    before = target.stat().st_mtime_ns
    assert (await client.get("/api/v1/providers")).status_code == 503
    monkeypatch.setattr(provider_scope_migration, "replace_configuration", replace)
    resumed = await migrate(client, source, {"scope": "user"}, plan)
    assert resumed.status_code == 200, resumed.text
    assert target.stat().st_mtime_ns == before
    assert (await migrate(client, source, {"scope": "user"}, plan)).json() == resumed.json()


async def test_service_busy_rejection_does_not_prepare_or_mutate_files(migration_service):
    app, client, workspace, root = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    plan = await preview(client, source, {"scope": "user"})
    before = (root / ".zeek/config.yaml").read_bytes()
    async with app.state.connections.business.maintenance.use():
        blocked = await migrate(client, source, {"scope": "user"}, plan)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["error"]["details"]["reason"] == "migration_service_busy"
    assert (root / ".zeek/config.yaml").read_bytes() == before
    assert not (app.state.settings.data_dir / "config.yaml").exists()


async def test_pending_migration_preserves_external_edits_and_keeps_model_use_blocked(
    migration_service, monkeypatch
):
    app, client, workspace, _ = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    plan = await preview(client, source, {"scope": "user"})
    replace = provider_scope_migration.replace_configuration
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Injected interruption")
        return replace(*args, **kwargs)

    monkeypatch.setattr(provider_scope_migration, "replace_configuration", fail_second)
    assert (await migrate(client, source, {"scope": "user"}, plan)).status_code == 503
    target = app.state.settings.data_dir / "config.yaml"
    target.write_bytes(target.read_bytes() + b"\n# External user edit\n")
    changed = target.read_bytes()
    monkeypatch.setattr(provider_scope_migration, "replace_configuration", replace)
    conflict = await migrate(client, source, {"scope": "user"}, plan)
    assert conflict.status_code == 409, conflict.text
    assert target.read_bytes() == changed
    assert (await client.get("/api/v1/providers")).status_code == 503


async def test_provider_can_move_between_projects_without_sharing_their_credentials(
    migration_service,
):
    app, client, first, root = migration_service
    first_scope = {"scope": "workspace", "workspace_id": first}
    other_root = root.parent / "other-project"
    other_root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(other_root), "name": "Other"},
        headers={"Idempotency-Key": "other-project"},
    )
    assert registered.status_code == 201, registered.text
    second = registered.json()["id"]
    target = {"scope": "workspace", "workspace_id": second}
    credential = await client.post(
        "/api/v1/credentials",
        json={
            "source": "system_keyring",
            "kind": "provider_api_key",
            "write_scope": first_scope,
            "secret": "project-move-secret",
        },
        headers={"Idempotency-Key": "project-key"},
    )
    assert credential.status_code == 201, credential.text
    old_key = credential.json()["id"]
    source = await make_provider(client, first_scope, credential=old_key)
    plan = await preview(client, source, target)
    assert plan["blockers"] == []
    assert plan["credential_copies"] == [old_key]
    denied = await migrate(client, source, target, plan)
    assert denied.status_code == 422, denied.text
    moved = await migrate(client, source, target, plan, copy_credentials=True)
    assert moved.status_code == 200, moved.text
    resource = moved.json()["provider"]
    new_key = resource["definition"]["credential_ref"]
    assert resource["source"]["scope_id"] == second
    assert new_key != old_key
    assert (
        await app.state.credentials.resolve(new_key, kind="provider_api_key", workspace_id=second)
        == "project-move-secret"
    )
    with pytest.raises(ServiceError):
        await app.state.credentials.resolve(new_key, kind="provider_api_key", workspace_id=first)
    with pytest.raises(ServiceError):
        await app.state.credentials.resolve(old_key, kind="provider_api_key", workspace_id=second)
    assert (
        await app.state.credentials.resolve(old_key, kind="provider_api_key", workspace_id=first)
        == "project-move-secret"
    )
    assert "AIHubMix" not in yaml.safe_load((root / ".zeek/config.yaml").read_text())["providers"]
    assert "AIHubMix" in yaml.safe_load((other_root / ".zeek/config.yaml").read_text())["providers"]
    assert (
        await migrate(client, source, target, plan, copy_credentials=True)
    ).json() == moved.json()


async def test_project_migration_blocks_sessions_that_would_lose_model_access(migration_service):
    _, client, first, root = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": first})
    session = await seed_session(
        client,
        json={
            "workspace_id": first,
            "execution_mode": "trusted_local",
            "model_ref": source.json()["id"] + "/test-model",
        },
        headers={"Idempotency-Key": "source-session"},
    )
    other_root = root.parent / "destination-project"
    other_root.mkdir()
    registered = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(other_root), "name": "Destination"},
        headers={"Idempotency-Key": "destination-project"},
    )
    assert registered.status_code == 201, registered.text
    target = {"scope": "workspace", "workspace_id": registered.json()["id"]}
    before = (root / ".zeek/config.yaml").read_bytes()
    plan = await preview(client, source, target)
    assert "session:" + session.json()["id"] in plan["blockers"]
    denied = await migrate(client, source, target, plan)
    assert denied.status_code == 409, denied.text
    assert (root / ".zeek/config.yaml").read_bytes() == before
    assert not (other_root / ".zeek/config.yaml").exists()
    assert (await client.get(session.headers["Location"])).json() == session.json()


@pytest.mark.parametrize("project", [False, True])
async def test_same_destination_is_rejected_without_mutating_provider(migration_service, project):
    app, client, workspace, root = migration_service
    scope = {"scope": "workspace", "workspace_id": workspace} if project else {"scope": "user"}
    source = await make_provider(client, scope)
    path = root / ".zeek/config.yaml" if project else app.state.settings.data_dir / "config.yaml"
    before = path.read_bytes()
    result = await client.post(
        source.headers["Location"] + "/scope-preview",
        json={"write_scope": scope},
        headers={"If-Match": source.headers["ETag"]},
    )
    assert result.status_code == 422, result.text
    assert result.json()["error"]["code"] == "invalid_request"
    assert path.read_bytes() == before
    assert (await client.get(source.headers["Location"])).json() == source.json()
