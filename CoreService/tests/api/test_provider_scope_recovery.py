"""Scope migration survives process restarts, cancellation, and conflicting external edits."""

import asyncio
import threading

import httpx
import pytest

from tests.api.test_provider_scope_migration import (
    make_provider,
    migrate,
    preview,
)
from tests.api.test_provider_scope_migration import (
    migration_service as migration_service,
)
from zeekagent.config import AppSettings
from zeekagent.domain.provider_migration import ProviderScopeMigration
from zeekagent.modules.execution.internal.application import provider_scope_migration
from zeekagent.modules.execution.internal.application.provider_scope_migration import (
    ProviderScopeMigrationService,
)
from zeekagent.modules.service.bootstrap import create_app


@pytest.mark.parametrize("external_edit", [False, True])
async def test_service_restart_reconciles_migration_or_preserves_external_edits(
    tmp_path, monkeypatch, external_edit
):
    settings = AppSettings(data_dir=tmp_path / "data")
    app = create_app(settings, start_executor=False)
    replace = provider_scope_migration.replace_configuration
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Injected shutdown")
        return replace(*args, **kwargs)

    async with app.router.lifespan_context(app):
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
            source = await make_provider(
                client, {"scope": "workspace", "workspace_id": workspace.json()["id"]}
            )
            target = {"scope": "user"}
            plan = await preview(client, source, target)
            monkeypatch.setattr(provider_scope_migration, "replace_configuration", fail_second)
            assert (await migrate(client, source, target, plan)).status_code == 503
            path = settings.data_dir / "config.yaml"
            if external_edit:
                path.write_bytes(path.read_bytes() + b"\n# Keep this external change\n")
            expected = path.read_bytes()
            written_at = path.stat().st_mtime_ns
    monkeypatch.setattr(provider_scope_migration, "replace_configuration", replace)
    restarted = create_app(settings, start_executor=False)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8765",
        ) as client:
            providers = await client.get("/api/v1/providers")
            assert path.read_bytes() == expected
            assert path.stat().st_mtime_ns == written_at
            if external_edit:
                assert providers.status_code == 503, providers.text
                assert (await client.get("/api/v1/health")).status_code == 200
                conflict = await migrate(client, source, target, plan)
                assert conflict.status_code == 409, conflict.text
            else:
                assert providers.status_code == 200, providers.text
                result = await migrate(client, source, target, plan)
                assert result.status_code == 200, result.text
                assert result.json()["provider"]["id"] == providers.json()["items"][0]["id"]


async def test_cancellation_waits_for_native_write_and_retry_preserves_completed_file(
    migration_service, monkeypatch
):
    app, client, workspace, _ = migration_service
    source = await make_provider(client, {"scope": "workspace", "workspace_id": workspace})
    target = {"scope": "user"}
    plan = await preview(client, source, target)
    replace = provider_scope_migration.replace_configuration
    entered, release = threading.Event(), threading.Event()

    def wait_for_release(*args, **kwargs):
        entered.set()
        if not release.wait(5):
            raise OSError("Test write was not released")
        return replace(*args, **kwargs)

    monkeypatch.setattr(provider_scope_migration, "replace_configuration", wait_for_release)
    request = ProviderScopeMigration.model_validate(
        {"write_scope": target, "preview_digest": plan["digest"]}
    )
    task = asyncio.create_task(
        ProviderScopeMigrationService(app.state.providers).migrate(
            source.json()["id"], request, source.json()["version"], "cancelled"
        )
    )
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        blocked = await migrate(client, source, target, plan, key="other")
        assert blocked.status_code == 409, blocked.text
        assert not task.done()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    path = app.state.settings.data_dir / "config.yaml"
    written_at = path.stat().st_mtime_ns
    monkeypatch.setattr(provider_scope_migration, "replace_configuration", replace)
    resumed = await migrate(client, source, target, plan, key="cancelled")
    assert resumed.status_code == 200, resumed.text
    assert path.stat().st_mtime_ns == written_at
