"""Workspace setting ownership and inheritance remain explicit and recoverable."""

import asyncio
import json

import pytest
import yaml
from sqlalchemy import select, update

from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from zeekagent.adapters.storage.api.settings_tables import settings_views


async def project(client, tmp_path):
    root = tmp_path / "scope-project"
    (root / ".zeek").mkdir(parents=True)
    path = root / ".zeek/config.yaml"
    path.write_text(json.dumps({"settings": {"permissions": {"max_level": "workspace_readonly"}}}))
    created = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "scope-project"},
    )
    assert created.status_code == 201, created.text
    return f"/api/v1/workspaces/{created.json()['id']}/configuration", path


async def patch(client, target, body, key):
    current = await client.get(target)
    return await client.patch(
        target,
        json=body,
        headers={"If-Match": current.headers["ETag"], "Idempotency-Key": key},
    )


@pytest.mark.parametrize("workspace", [False, True], ids=["user", "workspace"])
async def test_edit_after_version_check_preserves_the_external_setting(
    app, client, tmp_path, monkeypatch, workspace
):
    target, path = (
        await project(client, tmp_path)
        if workspace
        else ("/api/v1/service/settings", tmp_path / "config.yaml")
    )
    initial = await client.get(target)
    catalog = app.state.settings_service.catalog
    read = catalog.read
    external = b"settings:\n  memory:\n    top_k: 17\n"
    edited = False

    async def edit_after_read(scope):
        nonlocal edited
        revision = await read(scope)
        if revision.workspace == workspace and not edited:
            path.write_bytes(external)
            edited = True
        return revision

    monkeypatch.setattr(catalog, "read", edit_after_read)
    result = await client.patch(
        target,
        json={"memory": {"top_k": 12}},
        headers={"Idempotency-Key": "stale-editor", "If-Match": initial.headers["etag"]},
    )
    assert result.status_code in {409, 412}, result.text
    assert path.read_bytes() == external
    latest = await client.get(target)
    assert latest.headers["etag"] != initial.headers["etag"]
    assert (latest.json()["effective"] if workspace else latest.json())["memory"]["top_k"] == 17


async def test_unchanged_settings_remain_readable_while_an_unrelated_write_is_open(
    app, client, tmp_path
):
    target, _ = await project(client, tmp_path)
    paths = ["/api/v1/service/settings", target]
    before = [await client.get(path) for path in paths]
    acquired, release = asyncio.Event(), asyncio.Event()

    async def unrelated_write():
        async with app.state.connections.business.transaction():
            acquired.set()
            await release.wait()

    writer = asyncio.create_task(unrelated_write())
    try:
        await acquired.wait()
        async with asyncio.timeout(1):
            after = [await client.get(path) for path in paths]
    finally:
        release.set()
        await writer
    assert [r.status_code for r in after] == [200, 200]
    assert [(r.headers["etag"], r.json()) for r in after] == [
        (r.headers["etag"], r.json()) for r in before
    ]


async def test_workspace_exposes_inherited_values_separately_from_explicit_overrides(
    client, tmp_path
):
    await patch(client, "/api/v1/service/settings", {"memory": {"top_k": 9}}, "user")
    target, _ = await project(client, tmp_path)
    initial = (await client.get(target)).json()
    assert initial["overrides"] == {}
    assert initial["inherited"]["memory"]["top_k"] == 9
    changed = await patch(client, target, {"memory": {"retrieval_enabled": False}}, "local")
    assert changed.status_code == 200, changed.text
    assert changed.json()["overrides"] == {"memory": {"retrieval_enabled": False}}
    assert changed.json()["effective"]["memory"]["top_k"] == 9
    assert changed.json()["inherited"]["memory"]["retrieval_enabled"] is True


async def test_reset_removes_only_the_override_and_follows_subsequent_user_changes(
    client, tmp_path
):
    target, path = await project(client, tmp_path)
    await patch(client, target, {"memory": {"top_k": 3, "automatic_extraction": True}}, "local")
    await patch(client, "/api/v1/service/settings", {"memory": {"top_k": 8}}, "user-one")
    before = await client.get(target)
    headers = {"If-Match": before.headers["ETag"], "Idempotency-Key": "reset"}
    body = {"reset_fields": ["memory.top_k"]}
    result = await client.patch(target, json=body, headers=headers)
    assert result.status_code == 200, result.text
    assert result.json()["effective"]["memory"]["top_k"] == 8
    assert result.json()["overrides"] == {"memory": {"automatic_extraction": True}}
    stored = yaml.safe_load(path.read_text())
    assert stored["settings"]["memory"] == {"automatic_extraction": True}
    assert stored["settings"]["permissions"] == {"max_level": "workspace_readonly"}
    assert (await client.patch(target, json=body, headers=headers)).json() == result.json()
    await patch(client, "/api/v1/service/settings", {"memory": {"top_k": 12}}, "user-two")
    assert (await client.get(target)).json()["effective"]["memory"]["top_k"] == 12


@pytest.mark.parametrize(
    "body",
    [
        {"reset_fields": ["permissions.max_level"]},
        {"reset_fields": ["memory.embedding_provider_ref"]},
        {"reset_fields": ["limits.concurrent_runs"]},
        {"reset_fields": ["context.unknown"]},
        {"reset_fields": ["memory.top_k"], "memory": {"top_k": 7}},
        {"reset_fields": ["memory"], "memory": {"top_k": 7}},
    ],
)
async def test_reset_rejects_unsupported_or_ambiguous_paths_without_writing(client, tmp_path, body):
    target, path = await project(client, tmp_path)
    original = path.read_bytes()
    result = await patch(client, target, body, "invalid")
    assert result.status_code == 422, result.text
    assert path.read_bytes() == original


async def test_workspace_reset_recovers_without_repeating_the_file_mutation(
    client, app, tmp_path, monkeypatch
):
    target, path = await project(client, tmp_path)
    await patch(client, target, {"context": {"automatic_compression": False}}, "local")
    initial = await client.get(target)
    original_finalize = app.state.settings_service.finalize

    async def interrupted(*args):
        raise RuntimeError("Interrupted reset")

    monkeypatch.setattr(app.state.settings_service, "finalize", interrupted)
    headers = {"If-Match": initial.headers["ETag"], "Idempotency-Key": "recover-reset"}
    body = {"reset_fields": ["context.automatic_compression"]}
    with pytest.raises(RuntimeError, match="Interrupted reset"):
        await client.patch(target, json=body, headers=headers)
    assert "context" not in yaml.safe_load(path.read_text())["settings"]
    monkeypatch.setattr(app.state.settings_service, "finalize", original_finalize)
    recovered = await client.get(target)
    assert recovered.json()["effective"]["context"]["automatic_compression"] is True
    modified = path.stat().st_mtime_ns
    replay = await client.patch(target, json=body, headers=headers)
    assert replay.json() == recovered.json()
    assert path.stat().st_mtime_ns == modified


async def test_enriching_old_settings_views_preserves_configuration_version(client, app, tmp_path):
    target, _ = await project(client, tmp_path)
    before = await client.get(target)
    async with app.state.settings_service.database.transaction() as transaction:
        key = "settings-" + target.split("/")[-2]
        snapshot = await transaction.connection.scalar(
            select(settings_views.c.snapshot_json).where(settings_views.c.id == key)
        )
        snapshot.pop("inherited", None)
        snapshot.pop("overrides", None)
        await transaction.connection.execute(
            update(settings_views).where(settings_views.c.id == key).values(snapshot_json=snapshot)
        )
    after = await client.get(target)
    assert after.headers["ETag"] == before.headers["ETag"]
    assert after.json()["inherited"] == before.json()["inherited"]
    assert after.json()["effective"] == before.json()["effective"]
