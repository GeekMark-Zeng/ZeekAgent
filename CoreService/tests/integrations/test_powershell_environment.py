"""PowerShell startup must work without granting the surrounding disk's contents."""

import shutil
import sys

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
    DEFAULT_DRIVE_WARNING,
)
from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
    WorkspaceExecutor,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native isolation")
async def test_powershell_initializes_filesystem_without_external_read_access(tmp_path):
    executable = shutil.which("pwsh")
    if executable is None:
        pytest.skip("PowerShell is not installed")
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "input.txt").write_text("input")
    private = tmp_path / "private.txt"
    private.write_text("private")
    path = str(private).replace("'", "''")
    command = (
        "$ErrorActionPreference='Stop';"
        "Write-Output (Get-Content -LiteralPath ./input.txt);"
        f"try {{Get-Content -LiteralPath '{path}' -ErrorAction Stop; exit 17}} "
        "catch {Write-Output 'blocked'}"
    )
    executor = WorkspaceExecutor(root, tmp_path / "service", read_only=True)
    argv = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]
    await executor.preflight(argv, root, timeout_seconds=20)

    async def sink(stream, data):
        pass

    result = await executor.run(argv, root, sink, timeout_seconds=20, max_output_bytes=8192)
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert result.stderr.decode().strip() in {"", DEFAULT_DRIVE_WARNING}
    assert result.stdout.splitlines() == [b"input", b"blocked"]
    assert private.read_text() == "private"
