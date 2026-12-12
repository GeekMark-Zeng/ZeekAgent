"""Readiness and restart belong to a complete runtime, not just the SQLite handle."""

import httpx
import pytest

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.settings import SettingsService


async def test_open_storage_does_not_announce_readiness_before_services_are_bound(
    tmp_path, monkeypatch
):
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    original = SettingsService.recover
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
    ) as client:

        async def inspect_startup(service):
            assert await app.state.connections.ready()
            pending = await client.get("/readyz")
            assert pending.status_code == 503
            assert pending.json()["error"]["retryable"] is True
            health = (await client.get("/api/v1/health")).json()
            assert health["status"] == "unavailable" and health["storage"] == "ready"
            assert (await client.get("/api/v1/sessions?deleted=true")).status_code == 503
            await original(service)

        monkeypatch.setattr(SettingsService, "recover", inspect_startup)
        async with app.router.lifespan_context(app):
            assert (await client.get("/readyz")).status_code == 200
        assert (await client.get("/readyz")).status_code == 503


async def test_nested_start_does_not_tear_down_the_serving_runtime(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app):
        original = app.state.runs
        with pytest.raises(ServiceError) as busy:
            async with app.router.lifespan_context(app):
                pytest.fail("A live runtime was started twice.")
        assert busy.value.code == ErrorCode.DEPENDENCY_CONFLICT
        assert app.state.runs is original and await app.state.connections.ready()
    async with app.router.lifespan_context(app):
        assert app.state.runs is not original and await app.state.connections.ready()
