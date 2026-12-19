"""Bare Python uses the permitted service runtime without widening filesystem grants."""

import sys

import pytest

from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import shell_command
from zeekagent.adapters.processes.internal.integrations.native_process import (
    guard_interpreter,
)
from zeekagent.adapters.processes.internal.integrations.workspace_process import (
    toolchain_roots,
)
from zeekagent.domain.processes import ShellInput


@pytest.mark.skipif(sys.platform != "win32", reason="Windows interpreter boundary")
def test_bare_python_does_not_resolve_an_unsupported_host_installation(monkeypatch):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools.shutil.which",
        lambda program: "C:/Python314/python.exe",
    )
    assert shell_command(ShellInput(program="python", argv=["--version"])) == [
        guard_interpreter(),
        "--version",
    ]


def test_external_python_is_rejected_before_a_loader_dialog_can_start(tmp_path):
    executable = tmp_path / "Python314" / "python.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"Not executed by this policy test.")
    with pytest.raises(OSError, match="Python runtime.*outside.*permitted"):
        toolchain_roots([str(executable), "--version"], tmp_path)


def test_project_python_keeps_its_existing_workspace_grant_without_reading_its_parent(tmp_path):
    executable = tmp_path / "tools" / "python.exe"
    executable.parent.mkdir()
    executable.write_bytes(b"Not executed by this policy test.")
    roots = toolchain_roots([str(executable)], tmp_path, workspace_root=tmp_path)
    assert str(executable) in roots
    assert str(executable.parent) not in roots
