"""Startup diagnoses unavailable sandboxes and reclaims only persisted environment ownership."""

from types import SimpleNamespace

import httpx

from tests.api.test_operations import app as app
from tests.api.test_operations import running as running
from tests.integration.test_container_process import FakeContainer, FakeEngine
from zeekagent.adapters.engines.runtime.execution.internal.application.container_runtime import (
    ContainerRuntime,
)
from zeekagent.adapters.processes.internal.integrations.container_engine import (
    service_label,
)
from zeekagent.config import AppSettings
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.service.bootstrap import create_app


async def test_enabled_but_unavailable_engine_is_diagnosed_without_disabling_storage(
    tmp_path, monkeypatch
):
    def unavailable(settings):
        raise OSError("Engine unavailable")

    monkeypatch.setattr(
        "zeekagent.adapters.engines.runtime.execution.internal.application.container_runtime.connect_engine",
        unavailable,
    )
    app = create_app(
        AppSettings(
            data_dir=tmp_path, sandbox=SandboxSettings(enabled=True, image="sha256:" + "a" * 64)
        )
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            health = (await client.get("/api/v1/health")).json()
            assert health["storage"] == "ready" and health["status"] == "degraded"
            assert "sandbox_unavailable" in {item["code"] for item in health["diagnostics"]}
            capabilities = (await client.get("/api/v1/capabilities")).json()
            assert capabilities["execution_backends"] == ["trusted_local"]
            assert (await client.get("/readyz")).status_code == 200


async def test_startup_cleanup_uses_operation_identity_and_keeps_unknown_effect_blocked(
    app, running, monkeypatch
):
    settings = app.state.settings
    settings.sandbox = SandboxSettings(enabled=True, image="sha256:" + "a" * 64)
    operation = await app.state.operations.register(
        "container",
        {"tool": "run_shell"},
        {},
        ExecutionContext(mode="isolated", environment_id="zeek-owned"),
        run_id=running.id,
        generation=running.generation,
    )
    await app.state.operations.record_start(operation.id, operation.version)
    await app.state.operations.recover()
    owner = service_label(settings.data_dir)
    owned = FakeContainer(
        {
            "labels": {
                "zeek.owner": owner,
                "zeek.operation": operation.id,
                "zeek.environment": "zeek-owned",
            }
        },
        [],
        True,
    )
    unknown = FakeContainer(
        {
            "labels": {
                "zeek.owner": owner,
                "zeek.operation": "missing",
                "zeek.environment": "zeek-other",
            }
        },
        [],
        True,
    )
    engine = FakeEngine()
    engine.containers = SimpleNamespace(list=lambda **kwargs: [owned, unknown])
    engine.images = SimpleNamespace(
        get=lambda image: SimpleNamespace(id=image, attrs={"Os": "linux"})
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.runtime.execution.internal.application.container_runtime.connect_engine",
        lambda _: engine,
    )
    runtime = ContainerRuntime(app.state.connections.business, settings)
    await runtime.initialize()
    assert owned.removed and not unknown.removed
    assert engine.closed and runtime.available
    assert "unrecognized_container" in {item.code for item in runtime.diagnostics}
    assert (await app.state.operations.get(operation.id)).status == "unknown"
    assert (await app.state.runs.get(running.id)).status == "recovery_required"
