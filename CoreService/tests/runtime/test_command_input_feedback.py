"""Malformed command inputs remain correctable without executing guessed commands."""

import json
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import (
    install_transport,
    messages,
    tool_stream,
    workspace_session,
)
from zeekagent.domain.processes import ScopedShellInput
from zeekagent.modules.agent.internal.runtime.shell_tools import ShellTools
from zeekagent.modules.execution.internal.runtime.tool_validation import tool_validation_message


@pytest.mark.parametrize(
    "arguments,reason",
    [
        ({"argv": ["node", "--version"]}, "Missing execution target"),
        ({"argv": ["-e", "console.log(1)"]}, "Missing execution target"),
        ({"command": "node --version", "program": "node"}, "never both"),
        ({"program": "node", "shell": "powershell"}, "does not select a shell"),
    ],
)
async def test_command_validation_preserves_actionable_root_errors(
    execution, tmp_path, monkeypatch, arguments, reason
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    executor = AsyncMock()
    monkeypatch.setattr(ShellTools, "execute", executor)
    requests = install_transport(execution, [("run_shell", arguments)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("invalid-command"))

    assert (await runs.get(run.id)).status == "succeeded"
    executor.assert_not_awaited()
    returned = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert reason in returned["content"]
    saved = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert saved["content_blocks"][0]["data"]["status"] == "error"
    assert reason in saved["content_blocks"][0]["text"]


async def test_agent_corrects_argv_only_call_and_executes_direct_program_once(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    executor = AsyncMock(return_value={"stdout": "v26.5.1", "exit_code": 0})
    monkeypatch.setattr(ShellTools, "execute", executor)
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("run_shell", {"argv": ["node", "--version"]})])
        if calls == 2:
            failure = next(item for item in payload["messages"] if item["role"] == "tool")
            assert "program" in failure["content"]
            return tool_stream([("run_shell", {"program": "node", "argv": ["--version"]})])
        return chat_stream()

    transport(execution, respond)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("correct-command"))

    assert (await runs.get(run.id)).status == "succeeded"
    executor.assert_awaited_once()
    arguments = executor.await_args.args[0]
    assert arguments["program"] == "node"
    assert arguments["argv"] == ["--version"]
    results = [item for item in await messages(runs, session) if item["role"] == "tool"]
    assert [item["content_blocks"][0]["data"]["status"] for item in results] == ["error", "success"]
    assert json.loads(results[-1]["content_blocks"][0]["text"])["stdout"] == "v26.5.1"


def test_validation_feedback_omits_argument_values_and_bounds_error_count():
    with pytest.raises(ValidationError) as captured:
        ScopedShellInput.model_validate(
            {
                "program": "node",
                "argv": [{"secret": "private-argument-value"}] * 12,
            }
        )
    feedback = tool_validation_message(captured.value)
    assert "argv.0" in feedback
    assert "Input should be a valid string" in feedback
    assert "private-argument-value" not in feedback
    assert "4 additional input errors omitted" in feedback
    assert len(feedback) < 5000
