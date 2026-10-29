"""Exercise real child processes, stream limits, and process-tree ownership."""

import asyncio
import os
import subprocess
import sys

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
    process_environment,
)


def test_owned_duplex_process_roundtrips_without_exposing_environment(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
        NativeProcess,
    )

    monkeypatch.setenv("ZEEK_TEST_PROVIDER_SECRET", "must-not-leak")
    process = NativeProcess(
        [
            sys.executable,
            "-u",
            "-c",
            "import sys,os; print(os.getenv('ZEEK_TEST_PROVIDER_SECRET','absent'),flush=True); "
            "print(sys.stdin.readline().strip().upper(),flush=True)",
        ],
        tmp_path,
        process_environment(),
        duplex=True,
    )
    try:
        process.process.stdin.write(b"roundtrip\n")
        process.process.stdin.flush()
        assert process.process.stdout.readline().strip() == b"absent"
        assert process.process.stdout.readline().strip() == b"ROUNDTRIP"
    finally:
        process.close()
    assert process.process.poll() is not None


async def test_process_without_a_deadline_requires_an_owned_stop_event(tmp_path):
    async def sink(stream, data):
        raise AssertionError("Invalid execution must not start a process.")

    with pytest.raises(ValueError, match="positive"):
        await NativeExecutor().run(
            [sys.executable, "-c", "print('must not start')"],
            tmp_path,
            sink,
            timeout_seconds=None,
            max_output_bytes=100,
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object admission")
async def test_tree_admission_failure_does_not_launch_user_command(tmp_path, monkeypatch):
    marker = tmp_path / "should-not-exist"

    def reject(pid):
        raise OSError("The job assignment was denied.")

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.processes.internal.integrations.native_process.WindowsJob",
        reject,
    )

    async def sink(stream, data):
        raise AssertionError("No user output should be emitted.")

    with pytest.raises(OSError, match="job assignment"):
        await NativeExecutor().run(
            [sys.executable, "-c", f"from pathlib import Path; Path({str(marker)!r}).touch()"],
            tmp_path,
            sink,
            timeout_seconds=10,
            max_output_bytes=100,
        )
    assert not marker.exists()


async def test_streams_exit_code_closed_stdin_and_filtered_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEEK_TEST_PROVIDER_SECRET", "must-not-leak")
    output = {"stdout": b"", "stderr": b""}

    async def sink(stream, data):
        output[stream] += data

    result = await NativeExecutor().run(
        [
            sys.executable,
            "-c",
            "import sys,os; print(sys.stdin.read()); "
            "print(os.environ.get('ZEEK_TEST_PROVIDER_SECRET', 'absent')); "
            "print('error output', file=sys.stderr); sys.exit(7)",
        ],
        tmp_path,
        sink,
        timeout_seconds=10,
        max_output_bytes=65536,
    )
    assert result.exit_code == 7
    assert result.reason == "completed"
    assert result.stdout.strip() == b"absent"
    assert result.stderr.strip() == b"error output"
    assert output == {"stdout": result.stdout, "stderr": result.stderr}


@pytest.mark.parametrize("cause", ["timeout", "stop", "cancel"])
async def test_termination_kills_descendants_before_they_write(tmp_path, cause):
    started = asyncio.Event()
    stop = asyncio.Event()
    marker = tmp_path / "escaped.txt"
    child_code = (
        f"import time,pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).write_text('bad')"
    )
    root_code = (
        f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
        "print('child started', flush=True); time.sleep(20)"
    )

    async def sink(stream, data):
        if stream == "stdout" and b"child started" in data:
            started.set()

    task = asyncio.create_task(
        NativeExecutor().run(
            [sys.executable, "-c", root_code],
            tmp_path,
            sink,
            timeout_seconds=0.6 if cause == "timeout" else None if cause == "stop" else 10,
            max_output_bytes=65536,
            stop=stop,
        )
    )
    await asyncio.wait_for(started.wait(), 5)
    if cause == "stop":
        stop.set()
    elif cause == "cancel":
        task.cancel()
    if cause == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        result = await task
        assert result.reason == ("timeout" if cause == "timeout" else "cancelled")
        assert result.exit_code != 0
    await asyncio.sleep(2.2)
    assert not marker.exists()


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows virtual environment launchers can spawn before job assignment.",
)
async def test_delayed_job_assignment_does_not_leave_a_launcher_child_unowned(
    tmp_path, monkeypatch
):
    import time

    import zeekagent.modules.capabilities.processes.internal.integrations.native_process as native

    original = native.WindowsJob

    def delayed_assignment(pid):
        time.sleep(0.4)
        return original(pid)

    monkeypatch.setattr(native, "WindowsJob", delayed_assignment)
    marker = tmp_path / "escaped.txt"
    ready, stop = asyncio.Event(), asyncio.Event()

    async def sink(stream, data):
        if stream == "stdout" and b"ready" in data:
            ready.set()

    task = asyncio.create_task(
        NativeExecutor().run(
            [
                sys.executable,
                "-c",
                "import pathlib,time; print('ready',flush=True); "
                f"time.sleep(1.5); pathlib.Path({str(marker)!r}).write_text('escaped')",
            ],
            tmp_path,
            sink,
            timeout_seconds=5,
            max_output_bytes=4096,
            stop=stop,
        )
    )
    await asyncio.wait_for(ready.wait(), 5)
    stop.set()
    result = await asyncio.wait_for(task, 5)
    assert result.reason == "cancelled"
    assert not marker.exists(), "The command ran after its owning job was terminated."


async def test_output_limit_returns_bounded_prefix_and_stops_writer(tmp_path):
    collected = bytearray()

    async def sink(stream, data):
        collected.extend(data)

    result = await NativeExecutor().run(
        [
            sys.executable,
            "-c",
            "import sys,time; sys.stdout.write('x'*1000000); sys.stdout.flush(); time.sleep(20)",
        ],
        tmp_path,
        sink,
        timeout_seconds=10,
        max_output_bytes=12345,
    )
    assert result.reason == "error"
    assert result.stdout == bytes(collected) == b"x" * 12345
    assert result.stderr == b""


async def test_owner_crash_cleans_up_the_managed_tree(tmp_path):
    marker = tmp_path / "escaped.txt"
    started = tmp_path / "started.txt"
    code = (
        f"import pathlib,time; pathlib.Path({str(started)!r}).write_text('started'); "
        f"time.sleep(2); pathlib.Path({str(marker)!r}).write_text('bad')"
    )
    owner = (
        "import sys,os,time; "
        "from pathlib import Path; "
        "from zeekagent.modules.capabilities.processes.internal.integrations.native_process "
        "import NativeProcess,process_environment; "
        f"p=NativeProcess([sys.executable,'-c',{code!r}],"
        f"Path({str(tmp_path)!r}),process_environment()); "
        f"marker=Path({str(started)!r}); deadline=time.monotonic()+5; "
        "exec('while not marker.exists() and time.monotonic()<deadline: time.sleep(0.02)'); "
        "os._exit(42 if marker.exists() else 43)"
    )
    completed = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", owner],
        env=process_environment(),
        capture_output=True,
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    assert completed.returncode == 42, completed.stderr
    await asyncio.sleep(2.2)
    assert not marker.exists()
