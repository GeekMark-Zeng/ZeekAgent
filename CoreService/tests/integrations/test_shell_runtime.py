"""Check interpreter startup independently from commands with real side effects."""

import json
import os
import sys
from pathlib import Path

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
    ShellRuntimeUnavailable,
    shell_probe,
)


def test_unavailable_default_drive_warning_requires_successful_local_probe():
    warning = (
        b"Attempting to perform the InitializeDefaultDrives operation on the 'FileSystem' "
        b"provider failed.\r\n"
    )
    probe = shell_probe(["pwsh.exe", "-Command", "ignored"])
    assert probe is not None
    probe.validate(ProcessResult(0, "completed", b"ZEEK_SHELL_READY:7.6.6\n", warning))
    for stdout, stderr, code in [
        (b"", warning, 0),
        (b"ZEEK_SHELL_READY:7.6.6\n", warning, 1),
        (b"ZEEK_SHELL_READY:7.6.6\n", warning + b"Real startup failure", 0),
    ]:
        with pytest.raises(ShellRuntimeUnavailable):
            probe.validate(ProcessResult(code, "completed", stdout, stderr))


def test_powershell_probe_never_contains_the_workload():
    argv = ["C:/tools/pwsh.exe", "-Command", "Remove-Item ./owned.txt"]
    probe = shell_probe(argv)
    assert probe is not None
    assert probe.argv[0] == argv[0]
    assert "Remove-Item" not in " ".join(probe.argv)
    assert "-NoProfile" in probe.argv
    assert "Get-Item -LiteralPath ." in probe.argv[-1]


def test_program_arguments_do_not_trigger_shell_probe():
    assert shell_probe(["C:/tools/node.exe", "-e", "console.log('pwsh.exe')"]) is None


@pytest.mark.parametrize("stderr", [b"InitializeDefaultDrives failed", b"provider startup failed"])
async def test_preflight_rejects_startup_errors_even_when_exit_code_is_zero(
    tmp_path, monkeypatch, stderr
):
    from zeekagent.modules.capabilities.processes.internal.integrations import (
        workspace_process as module,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    executable = tmp_path / "pwsh.exe"
    executable.touch()
    monkeypatch.setattr(module, "workspace_executor_binary", lambda: executable)

    async def capabilities(self, argv, cwd, sink, **kwargs):
        return ProcessResult(
            0,
            "completed",
            json.dumps(
                {
                    "tier": "base-container",
                    "needsDaclAugmentation": False,
                    "probes": {
                        "baseContainerApiPresent": True,
                        "baseContainerSupportsDenyPaths": True,
                        "uiCapabilities": dict.fromkeys(module.UI_CAPABILITIES, True),
                    },
                }
            ).encode(),
            b"",
        )

    async def shell(self, argv, cwd, sink, **kwargs):
        assert "Remove-Item" not in " ".join(argv)
        assert self.read_only is True
        probe = shell_probe(argv)
        assert probe is not None
        return ProcessResult(0, "completed", b"ZEEK_SHELL_READY:7.6.6\n", stderr)

    monkeypatch.setattr(module.NativeExecutor, "run", capabilities)
    monkeypatch.setattr(module.WorkspaceExecutor, "run", shell)
    with pytest.raises(ShellRuntimeUnavailable, match="workload was not started"):
        await module.WorkspaceExecutor(workspace, tmp_path / "data").preflight(
            [str(executable), "-Command", "Remove-Item ./owned.txt"],
            workspace,
            timeout_seconds=5,
        )


async def test_preflight_never_starts_a_workspace_supplied_shell(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations import (
        workspace_process as module,
    )

    executable = tmp_path / "pwsh.exe"
    executable.touch()

    async def forbidden(*args, **kwargs):
        raise AssertionError("No unrecorded process may execute workspace-controlled shell code.")

    monkeypatch.setattr(module.NativeExecutor, "run", forbidden)
    with pytest.raises(ShellRuntimeUnavailable, match="workspace-controlled"):
        await module.WorkspaceExecutor(tmp_path, tmp_path / "data").preflight(
            [str(executable), "-Command", "ignored"],
            tmp_path,
            timeout_seconds=5,
        )


async def test_shell_selection_uses_same_family_without_running_workload(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations import (
        workspace_process as module,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    paths = [tmp_path / "first", tmp_path / "second"]
    for path in paths:
        path.mkdir()
        (path / "pwsh.exe").touch()
    monkeypatch.setenv("PATH", os.pathsep.join(str(path) for path in paths))
    attempts = []

    async def preflight(self, argv, cwd, **kwargs):
        attempts.append(argv[0])
        if Path(argv[0]).parent == paths[0]:
            raise ShellRuntimeUnavailable("PowerShell startup failed; workload was not started")

    monkeypatch.setattr(module.WorkspaceExecutor, "preflight", preflight)
    script = "Write-Output 'the workload'"
    result = await module.WorkspaceExecutor(workspace, tmp_path / "data").prepare_shell(
        [str(paths[0] / "pwsh.exe"), "-Command", script],
        workspace,
        timeout_seconds=5,
    )
    assert result == [str(paths[1] / "pwsh.exe"), "-Command", script]
    assert attempts == [str(path / "pwsh.exe") for path in paths]


async def test_shell_selection_never_reinterprets_powershell_as_cmd(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations import (
        workspace_process as module,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    installed = tmp_path / "installed"
    installed.mkdir()
    for name in ("pwsh.exe", "cmd.exe", "powershell.exe"):
        (installed / name).touch()
    monkeypatch.setenv("PATH", str(installed))
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    attempts = []

    async def preflight(self, argv, cwd, **kwargs):
        attempts.append(Path(argv[0]).name)
        raise ShellRuntimeUnavailable("PowerShell startup failed; workload was not started")

    monkeypatch.setattr(module.WorkspaceExecutor, "preflight", preflight)
    with pytest.raises(ShellRuntimeUnavailable, match="workload was not started"):
        await module.WorkspaceExecutor(workspace, tmp_path / "data").prepare_shell(
            [str(installed / "pwsh.exe"), "-Command", "Write-Output 'test'"],
            workspace,
            timeout_seconds=5,
        )
    assert attempts == ["pwsh.exe"]


def test_system_powershell_remains_a_candidate_when_path_contains_only_portable_runtime(
    tmp_path, monkeypatch
):
    from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
        shell_candidates,
    )
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        toolchain_roots,
    )

    portable = tmp_path / "portable"
    portable.mkdir()
    (portable / "pwsh.exe").touch()
    installed = tmp_path / "programs" / "PowerShell" / "7"
    installed.mkdir(parents=True)
    (installed / "pwsh.exe").touch()
    monkeypatch.setenv("PATH", str(portable))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "programs"))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    argv = [str(portable / "pwsh.exe"), "-Command", "Write-Output 'test'"]
    candidates = shell_candidates(argv, excluded_roots=())
    assert [str(installed / "pwsh.exe"), *argv[1:]] in candidates
    roots = toolchain_roots([str(installed / "pwsh.exe")], tmp_path)
    assert any(
        installed.is_relative_to(root)
        for root in map(Path, roots)
        if root != str(installed / "pwsh.exe")
    )
    assert str(portable) not in toolchain_roots(argv, tmp_path)


def test_clone_toolchain_grants_never_include_original_source(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        workspace_policy,
    )

    original = tmp_path / "original"
    original.mkdir()
    tool = original / "git.exe"
    tool.touch()
    clone = tmp_path / "clone"
    clone.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    executable = runtime / "custom-tool.exe"
    executable.touch()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr("shutil.which", lambda *args, **kwargs: str(tool))
    policy = workspace_policy(
        [str(executable), "-c", "print('test')"],
        clone,
        clone,
        scratch,
        5,
        denied_paths=(original,),
    )
    assert str(original) in policy["filesystem"]["deniedPaths"]
    assert str(original) not in policy["filesystem"]["readonlyPaths"]
    assert str(runtime) not in policy["filesystem"]["readonlyPaths"]
    assert str(executable) in policy["filesystem"]["readonlyPaths"]


def test_clone_cannot_run_an_executable_from_denied_source(tmp_path):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        workspace_policy,
    )

    original = tmp_path / "original"
    original.mkdir()
    executable = original / "program.exe"
    executable.touch()
    clone = tmp_path / "clone"
    clone.mkdir()
    with pytest.raises(OSError, match="inside a denied source workspace"):
        workspace_policy(
            [str(executable)],
            clone,
            clone,
            tmp_path,
            5,
            denied_paths=(original,),
        )


def test_path_discovery_does_not_grant_an_unapproved_runtime_directory(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
        workspace_policy,
    )

    external = tmp_path / "other-project" / ".venv" / "Scripts"
    external.mkdir(parents=True)
    runtime = external / "node.exe"
    runtime.touch()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr("shutil.which", lambda *args, **kwargs: str(runtime))
    policy = workspace_policy(
        [sys.executable, "-c", "print('test')"],
        workspace,
        workspace,
        tmp_path,
        5,
    )
    granted = [Path(path) for path in policy["filesystem"]["readonlyPaths"]]
    assert not any(external.is_relative_to(path) for path in granted)
