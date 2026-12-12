"""Exercise service recovery and cleanup without an HTTP server or model credentials."""

import asyncio
from typing import get_args

import pytest

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobKind
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import (
    SDK_VERSION,
    shared_assets_digest,
)
from zeekagent.modules.execution.api.authorizations import AuthorizationService
from zeekagent.modules.service.api.runtime import CoreRuntime
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher
from zeekagent.modules.storage.api.connections import Connections


async def test_serving_runtime_supports_every_declared_job_kind(tmp_path):
    runtime = CoreRuntime(AppSettings(data_dir=tmp_path))
    async with runtime.serve() as services:
        assert services.accepting_requests
        assert services.dispatcher and services.task_scheduler
        assert services.job_dispatcher
        assert set(services.job_dispatcher.handlers) == set(get_args(JobKind))
    assert not services.accepting_requests
    assert not await runtime.connections.ready()


async def test_disabled_executor_recovers_storage_without_enabling_dispatch(tmp_path):
    async with CoreRuntime(AppSettings(data_dir=tmp_path), start_executor=False).serve() as state:
        assert state.accepting_requests and await state.connections.ready()
        assert state.dispatcher is state.job_dispatcher is state.task_scheduler is None
        assert state.provider_tests is state.model_discovery is None


async def test_failed_worker_start_releases_storage_and_allows_retry(tmp_path, monkeypatch):
    settings = AppSettings(data_dir=tmp_path)
    runtime = CoreRuntime(settings)
    original = JobDispatcher.start

    async def fail_after_start(dispatcher):
        await original(dispatcher)
        raise RuntimeError("Injected startup failure")

    with monkeypatch.context() as patch:
        patch.setattr(JobDispatcher, "start", fail_after_start)
        with pytest.raises(RuntimeError, match="Injected startup failure"):
            async with runtime.serve():
                pytest.fail("A partially started runtime was advertised.")
    async with runtime.serve() as services:
        assert services.accepting_requests and services.job_dispatcher
        assert await services.connections.ready()


async def test_repeated_cancellation_joins_cleanup_before_releasing_ownership(
    tmp_path, monkeypatch
):
    settings = AppSettings(data_dir=tmp_path)
    runtime = CoreRuntime(settings, start_executor=False)
    closing = asyncio.Event()
    release = asyncio.Event()
    original = AuthorizationService.shutdown

    async def delayed(service):
        closing.set()
        await release.wait()
        await original(service)

    async def run_until_cancelled():
        async with runtime.serve() as services:
            ready.set_result(services)
            await asyncio.Event().wait()

    monkeypatch.setattr(AuthorizationService, "shutdown", delayed)
    ready = asyncio.get_running_loop().create_future()
    owner = asyncio.create_task(run_until_cancelled())
    state = await asyncio.wait_for(ready, timeout=5)
    owner.cancel()
    await asyncio.wait_for(closing.wait(), timeout=5)
    owner.cancel()
    try:
        assert not state.accepting_requests
        with pytest.raises(ServiceError) as held:
            async with runtime.serve():
                pytest.fail("The previous runtime has not finished shutdown.")
        assert held.value.code == ErrorCode.DEPENDENCY_CONFLICT
        assert await state.connections.ready()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await owner
    replacement = Connections(settings)
    await replacement.open()
    try:
        assert await replacement.ready()
    finally:
        await replacement.close()


async def test_browser_pairing_cannot_resume_across_runtime_generations(tmp_path):
    runtime = CoreRuntime(
        AppSettings(data_dir=tmp_path), start_executor=False, browser_host_secret="private"
    )
    capability = {
        "protocol": 1,
        "sdk": SDK_VERSION,
        "electron": "45",
        "chromium": "156",
        "assets": shared_assets_digest(),
        "host": "a" * 64,
    }
    async with runtime.serve() as first:
        epoch = first.browser_host.register(capability)
        first.browser_host.open_events(epoch)
        job = first.browser_host.submit(tmp_path, {}, {"run_id": "original"})

    async with runtime.serve() as second:
        with pytest.raises(PermissionError):
            second.browser_host.reconnect(epoch)
        assert job.closed
        with pytest.raises(PermissionError):
            first.browser_host.reconnect(epoch)
        second.browser_host.authenticate("private")
        current = second.browser_host.register(capability)
        second.browser_host.open_events(current)
        assert current != epoch
        with pytest.raises(PermissionError):
            second.browser_host.claim(job.id, current)
