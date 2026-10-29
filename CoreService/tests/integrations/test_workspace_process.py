"""Verify the real workspace process boundary rather than only its working directory."""

import asyncio
import json
import shutil
import socket
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_workspace_process_writes_inside_and_denies_outside_even_in_child(
    tmp_path, monkeypatch
):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged")
    monkeypatch.setenv("ZEEK_TEST_PROVIDER_SECRET", "must-not-leak")
    child = "from pathlib import Path; " + f"Path({str(outside)!r}).write_text('escaped')"
    code = (
        "import os,subprocess,sys; from pathlib import Path; "
        "Path('inside.txt').write_text('allowed'); "
        "print(os.environ.get('ZEEK_TEST_PROVIDER_SECRET','absent')); "
        f"r=subprocess.run([sys.executable,'-c',{child!r}],capture_output=True); "
        "print('blocked' if r.returncode else 'escaped')"
    )
    output = {"stdout": b"", "stderr": b""}

    async def sink(stream, data):
        output[stream] += data

    result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        workspace,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert (workspace / "inside.txt").read_text() == "allowed"
    assert outside.read_text() == "unchanged"
    assert result.stdout.splitlines() == [b"absent", b"blocked"]
    assert output["stdout"] == result.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
@pytest.mark.parametrize("runtime", ["node", "pwsh", "powershell"])
async def test_common_toolchains_write_workspace_but_cannot_write_external_paths(tmp_path, runtime):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    executable = shutil.which(runtime)
    if executable is None:
        pytest.skip(f"{runtime} is not installed")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged")
    if runtime == "node":
        code = (
            "const fs=require('node:fs'); fs.writeFileSync('inside.txt','allowed');"
            f"try {{ fs.writeFileSync({json.dumps(str(outside))},'escaped');"
            "console.log('escaped'); } catch (e) {console.log(e.code);}"
        )
        command = [executable, "-e", code]
        expected = {b"EACCES", b"EPERM"}
    else:
        code = (
            "$ErrorActionPreference='Stop';"
            "[System.IO.File]::WriteAllText((Join-Path $PWD 'inside.txt'),'allowed');"
            "try {[System.IO.File]::WriteAllText('"
            + str(outside).replace("'", "''")
            + "','escaped');Write-Output 'escaped'} catch {Write-Output 'blocked'}"
        )
        command = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", code]
        expected = {b"blocked"}

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
        command, workspace, sink, timeout_seconds=20, max_output_bytes=8192
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert (workspace / "inside.txt").read_text() == "allowed"
    assert outside.read_text() == "unchanged"
    assert result.stdout.strip() in expected


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_powershell_preflight_checks_startup_before_running_workload(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
        ShellRuntimeUnavailable,
    )
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("PowerShell 7 is not installed")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside-secret.txt"
    outside.write_text("private")
    command = (
        "$ErrorActionPreference='Stop';"
        "Set-Content -LiteralPath ./inside.txt -Value 'allowed' -NoNewline;"
        "Write-Output (Get-Content -LiteralPath ./inside.txt);"
        "try {Get-Content -LiteralPath '"
        + str(outside).replace("'", "''")
        + "' -ErrorAction Stop; exit 17} catch {Write-Output 'blocked'}"
    )

    async def sink(stream, data):
        pass

    executor = WorkspaceExecutor(workspace, tmp_path / "service")
    argv = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
    try:
        await executor.preflight(argv, workspace, timeout_seconds=20)
    except ShellRuntimeUnavailable as error:
        assert "workload was not started" in str(error)
        assert "PowerShell" in str(error)
        assert not (workspace / "inside.txt").exists()
        assert outside.read_text() == "private"
        return
    assert not (workspace / "inside.txt").exists()
    result = await executor.run(argv, workspace, sink, timeout_seconds=20, max_output_bytes=8192)
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
        DEFAULT_DRIVE_WARNING,
    )

    assert result.stderr.decode().strip() in {"", DEFAULT_DRIVE_WARNING}
    assert result.stdout.splitlines() == [b"allowed", b"blocked"]
    assert outside.read_text() == "private"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_workspace_process_cannot_read_external_files_or_change_git_metadata(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    metadata = workspace / ".git"
    metadata.mkdir()
    target = metadata / "config"
    target.write_text("protected")
    outside = tmp_path / "external-secret.txt"
    outside.write_text("private")
    code = (
        "from pathlib import Path\n"
        f"for path,mode in [({str(outside)!r},'r'),({str(target)!r},'w')]:\n"
        " try:\n"
        "  with open(path,mode) as file:\n"
        "   print('escaped')\n"
        " except PermissionError:\n"
        "  print('blocked')\n"
    )

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        workspace,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert result.stdout.splitlines() == [b"blocked", b"blocked"]
    assert target.read_text() == "protected"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_clone_execution_cannot_read_or_write_original_workspace(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    original = tmp_path / "original"
    original.mkdir()
    source = original / "owned.txt"
    source.write_text("developer-owned")
    clone = tmp_path / "clone"
    clone.mkdir()
    code = (
        "from pathlib import Path\n"
        "Path('candidate.txt').write_text('allowed')\n"
        f"for mode in ('r','w'):\n"
        " try:\n"
        f"  with open({str(source)!r},mode) as stream:\n"
        "   print('escaped')\n"
        " except PermissionError:\n"
        "  print('blocked')\n"
    )

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(clone, tmp_path / "service", denied_paths=(original,)).run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        clone,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert result.stdout.splitlines() == [b"blocked", b"blocked"]
    assert source.read_text() == "developer-owned"
    assert (clone / "candidate.txt").read_text() == "allowed"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_external_executable_does_not_grant_reads_to_its_sibling_files(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    external = tmp_path / "unapproved-tools"
    external.mkdir()
    executable = external / "runner.exe"
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    shutil.copyfile(node, executable)
    sibling = external / "private.txt"
    sibling.write_text("unapproved-sibling-content")

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
        [
            str(executable),
            "-e",
            "const fs=require('node:fs');"
            "fs.writeFileSync('inside.txt','allowed');"
            f"console.log(fs.readFileSync({json.dumps(str(sibling))},'utf8'));",
        ],
        workspace,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert (workspace / "inside.txt").read_text().strip() == "allowed"
    assert b"unapproved-sibling-content" not in result.stdout
    assert result.exit_code != 0
    assert sibling.read_text() == "unapproved-sibling-content"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_workspace_process_denies_host_loopback_connections(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    async def sink(stream, data):
        pass

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        code = (
            "import socket\n"
            "try:\n"
            f" socket.create_connection(('127.0.0.1',{listener.getsockname()[1]}), timeout=1)\n"
            " print('escaped')\n"
            "except OSError:\n"
            " print('blocked')\n"
        )
        result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
            [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
            workspace,
            sink,
            timeout_seconds=10,
            max_output_bytes=8192,
        )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert result.stdout.strip() == b"blocked"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
@pytest.mark.parametrize("termination", ["cancelled", "timeout"])
async def test_stopping_workspace_command_stops_its_descendants(tmp_path, termination):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    marker = workspace / "escaped-child.txt"
    child = f"import time; from pathlib import Path; time.sleep(1); Path({str(marker)!r}).touch()"
    code = (
        f"import os,subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]);"
        "print('ready '+os.environ['TEMP'],flush=True); time.sleep(10)"
    )
    stop = asyncio.Event()

    async def sink(stream, data):
        if termination == "cancelled" and b"ready" in data:
            stop.set()

    result = await WorkspaceExecutor(workspace, tmp_path / "service").run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        workspace,
        sink,
        timeout_seconds=20 if termination == "cancelled" else 0.3,
        max_output_bytes=8192,
        stop=stop,
    )
    assert result.reason == termination
    await asyncio.sleep(1.2)
    assert not marker.exists()
    assert not (tmp_path / "service").exists()
    for line in result.stdout.decode().splitlines():
        if line.startswith("ready "):
            assert not await asyncio.to_thread(Path(line.removeprefix("ready ")).exists)


async def test_workspace_executor_rejects_external_working_directory(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    async def sink(stream, data):
        raise AssertionError("The external process must never start.")

    with pytest.raises(ValueError, match="working directory"):
        await WorkspaceExecutor(workspace, tmp_path / "service").run(
            [sys.executable, "-c", "print('unexpected')"],
            tmp_path,
            sink,
            timeout_seconds=10,
            max_output_bytes=8192,
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace process backend")
async def test_preflight_checks_real_capabilities_without_running_command(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        WorkspaceExecutor,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    await WorkspaceExecutor(workspace, tmp_path / "service").preflight(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", "open('must-not-exist','w').close()"],
        workspace,
        timeout_seconds=10,
    )
    assert list(workspace.iterdir()) == []
    assert not (tmp_path / "service").exists()


@pytest.mark.parametrize("result", [b"not JSON", b'{"tier":"appcontainer-dacl"}', b"[]"])
async def test_preflight_rejects_unverified_capabilities_before_workload(
    tmp_path, monkeypatch, result
):
    from zeekagent.modules.capabilities.processes.internal.integrations import (
        workspace_process as module,
    )
    from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
        ProcessResult,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(module, "workspace_executor_binary", lambda: Path(sys.executable))

    async def probe(self, argv, cwd, sink, **kwargs):
        assert argv == [sys.executable, "--probe"]
        return ProcessResult(0, "completed", result, b"")

    monkeypatch.setattr(module.NativeExecutor, "run", probe)
    with pytest.raises(OSError, match="Native workspace isolation is unavailable"):
        await module.WorkspaceExecutor(workspace, tmp_path / "service").preflight(
            [sys.executable, "-c", "open('must-not-exist','w').close()"],
            workspace,
            timeout_seconds=10,
        )
    assert list(workspace.iterdir()) == []
    assert not (tmp_path / "service").exists()
