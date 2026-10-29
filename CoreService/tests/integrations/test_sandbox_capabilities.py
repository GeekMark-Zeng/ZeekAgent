"""Only host capabilities are shared; changed binaries and cancelled probes are retried."""

import asyncio

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.sandbox_capabilities import (
    cached_capability,
)


async def test_concurrent_probes_share_result_and_binary_changes_invalidate_it(tmp_path):
    binary = tmp_path / "runner.exe"
    binary.write_bytes(b"first")
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)

    await asyncio.gather(*(cached_capability(binary, probe) for _ in range(4)))
    assert calls == 1
    binary.write_bytes(b"changed-binary")
    await cached_capability(binary, probe)
    assert calls == 2


async def test_cancelled_capability_probe_does_not_publish_success(tmp_path):
    binary = tmp_path / "runner.exe"
    binary.touch()
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await cached_capability(binary, probe)
    await cached_capability(binary, probe)
    assert calls == 2


async def test_failed_capability_probes_back_off_without_granting_access(tmp_path):
    binary = tmp_path / "runner.exe"
    binary.touch()
    calls = 0

    async def probe():
        nonlocal calls
        calls += 1
        raise OSError("Native isolation unavailable")

    for _ in range(2):
        with pytest.raises(OSError, match="Native isolation unavailable"):
            await cached_capability(binary, probe)
    assert calls == 1
