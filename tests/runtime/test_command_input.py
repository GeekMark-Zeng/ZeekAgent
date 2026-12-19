"""Commands describe one interpreter or direct executable and exact publishable files."""

import sys

import pytest
from pydantic import ValidationError

from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import shell_command
from zeekagent.domain.processes import ScopedShellInput


def test_direct_program_keeps_arguments_separate_without_a_shell():
    request = ScopedShellInput.model_validate(
        {"program": sys.executable, "argv": ["-c", "print('a & b')"], "write_paths": []}
    )
    assert shell_command(request) == [sys.executable, "-c", "print('a & b')"]


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"command": "echo hi", "program": "node"},
        {"command": "echo hi", "argv": ["--version"]},
        {"program": "node", "argv": ["bad\x00argument"]},
        {"program": "node", "shell": "powershell"},
        {"command": "echo hi", "write_paths": ["../other.txt"]},
        {"command": "echo hi", "write_paths": [".git/config"]},
        {"command": "echo hi", "write_paths": ["file.txt", "file.txt"]},
        {"command": "echo hi", "write_paths": [], "background": True},
        {
            "command": "echo hi",
            "write_paths": [],
            "sandbox_permissions": "require_escalated",
            "justification": "test",
        },
    ],
)
def test_invalid_or_unbounded_scoped_commands_are_rejected(arguments):
    with pytest.raises(ValidationError):
        ScopedShellInput.model_validate(arguments)
