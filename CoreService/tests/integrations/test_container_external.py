"""Opt-in real Linux container checks; never pull images or use a remote engine in tests."""

import asyncio
import os
import time

import pytest

from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.integrations.container_engine import (
    connect_engine,
    container_options,
    probe_image,
    service_label,
)
from zeekagent.integrations.container_mcp import ContainerMcpChannel, ContainerMcpSpec
from zeekagent.integrations.container_process import ContainerExecutor, joined_thread

pytestmark = pytest.mark.external


async def test_real_container_duplex_stream_preserves_read_only_mount(tmp_path, sandbox_settings):
    root = tmp_path / "copy"
    root.mkdir()
    (root / "marker.txt").write_text("original")
    source = (
        "import os,pathlib,sys; "
        "assert os.getuid()>0; "
        "assert not os.access('/workspace/marker.txt', os.W_OK); "
        "assert not os.access('/run/zeek/heartbeat', os.W_OK); "
        "print(os.environ['EXPLICIT']+':'+sys.stdin.readline().strip(),flush=True); "
        "sys.stdin.readline()"
    )
    channel = ContainerMcpChannel(
        ContainerMcpSpec(
            sandbox_settings,
            root,
            root,
            tmp_path,
            "mcp-real",
            "zeek-duplex-" + service_label(tmp_path),
        ),
        ["/usr/local/bin/python", "-I", "-c", source],
        {"EXPLICIT": "scoped"},
        4096,
    )
    try:
        await channel.open()
        await joined_thread(channel.write, b"hello\n")
        frame = await joined_thread(channel.read_frame)
        assert frame == (1, b"scoped:hello\n")
        await channel.renew()
    finally:
        await channel.close()
    assert (root / "marker.txt").read_text() == "original"


@pytest.fixture
def sandbox_settings():
    image = os.environ.get("ZEEK_TEST_SANDBOX_IMAGE")
    if not image:
        pytest.skip("Set ZEEK_TEST_SANDBOX_IMAGE to an installed immutable Linux Python image ID.")
    return SandboxSettings(
        enabled=True, image=image, endpoint=os.environ.get("ZEEK_TEST_SANDBOX_ENDPOINT")
    )


async def test_real_container_has_only_copy_write_access_and_no_network(tmp_path, sandbox_settings):
    await joined_thread(probe_image, sandbox_settings)
    root = tmp_path / "copy"
    root.mkdir()
    marker = tmp_path / "host-secret.txt"
    marker.write_text("host-only")
    source = (
        "import os,pathlib,socket; "
        "assert os.getuid()>0; assert not pathlib.Path('/var/run/docker.sock').exists(); "
        "assert not pathlib.Path('/workspace/../host-secret.txt').exists(); "
        "pathlib.Path('/workspace/result.txt').write_text('isolated'); "
        "s=socket.socket(); s.settimeout(.2); assert s.connect_ex(('1.1.1.1',443))!=0; "
        "assert not os.access('/run/zeek/heartbeat', os.W_OK); print('verified')"
    )

    async def output(name, data):
        pass

    executor = ContainerExecutor(
        sandbox_settings, root, tmp_path, "operation-real", "zeek-test-" + service_label(tmp_path)
    )
    result = await executor.run(
        ["/usr/local/bin/python", "-I", "-c", source],
        root,
        output,
        timeout_seconds=20,
        max_output_bytes=4096,
    )
    assert result.exit_code == 0, result
    assert result.stdout.strip() == b"verified"
    assert (root / "result.txt").read_text() == "isolated"
    assert marker.read_text() == "host-only"


async def test_real_container_guard_ends_descendants_when_service_lease_expires(
    tmp_path, sandbox_settings
):
    client = await joined_thread(connect_engine, sandbox_settings)
    name = "zeek-lease-" + service_label(tmp_path)
    options = container_options(
        sandbox_settings,
        tmp_path,
        tmp_path,
        ["/usr/local/bin/python", "-c", "import time; time.sleep(60)"],
        name,
        service_label(tmp_path),
        "lease-test",
        60,
    )
    container = await joined_thread(client.containers.create, **options)
    try:
        await joined_thread(container.start)
        deadline = time.monotonic() + sandbox_settings.lease_seconds + 10
        while time.monotonic() < deadline:
            await joined_thread(container.reload)
            if not container.attrs["State"]["Running"]:
                break
            await asyncio.sleep(0.2)
        assert not container.attrs["State"]["Running"]
        assert container.attrs["State"]["ExitCode"] == 125
    finally:
        await joined_thread(container.remove, force=True)
        await joined_thread(client.close)
