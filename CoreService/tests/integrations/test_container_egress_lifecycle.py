"""Distinguish an exited command's proxy EOF from losing egress during a live effect."""

import asyncio

import pytest

from tests.integrations.test_container_process import FakeEngine
from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.processes.internal.integrations.container_process import (
    ContainerExecutor,
)


@pytest.mark.parametrize("running", [False, True])
async def test_proxy_eof_fails_only_a_still_running_container(tmp_path, monkeypatch, running):
    engine = FakeEngine(block=running)
    bridges = []

    class EndedProxy:
        def __init__(self, *args):
            self.failure = OSError("Proxy EOF")
            self.task = None
            self.closed = False
            bridges.append(self)

        async def start(self):
            engine.created[0].attrs["State"]["Running"] = running

        def check(self):
            raise self.failure

        async def close(self):
            self.closed = True

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.processes.internal.integrations.container_process.EgressBridge",
        EndedProxy,
    )
    settings = SandboxSettings(enabled=True, image="sha256:" + "a" * 64)

    async def authorize(target):
        pass

    async def output(name, data):
        pass

    executor = ContainerExecutor(
        settings,
        tmp_path,
        tmp_path,
        "operation",
        "environment",
        connect=lambda _: engine,
        network_targets=[NetworkTarget(host="example.com", port=443)],
        authorize_network=authorize,
    )
    async with asyncio.timeout(10):
        if running:
            with pytest.raises(ServiceError):
                await executor.run(
                    ["echo", "test"], tmp_path, output, timeout_seconds=5, max_output_bytes=100
                )
        else:
            result = await executor.run(
                ["echo", "test"], tmp_path, output, timeout_seconds=5, max_output_bytes=100
            )
            assert result.exit_code == 0 and result.stdout == b"out"
    assert engine.created[0].removed and engine.closed and bridges[0].closed
