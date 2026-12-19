"""Configured command checks use managed receipts without a verifier model request."""

import json
from types import SimpleNamespace

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)


@pytest.mark.parametrize("exit_code", [0, 1])
async def test_configured_command_check_never_calls_a_model(
    execution, tmp_path, monkeypatch, exit_code
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, _, requests, path, document = execution
    driver.settings.working_copies.include = ["file.txt", "guide.md"]
    document["settings"]["pipeline"] = {
        "verification": {
            "enabled": True,
            "automatic": False,
            "max_repairs": 0,
            "checks": [
                {
                    "name": "syntax",
                    "executor": "command",
                    "stage": "lint",
                    "command": {"program": "fixture-check", "argv": []},
                    "instructions": "Check that the guide matches the required text.",
                }
            ],
        }
    }
    path.write_text(json.dumps(document))
    session = await workspace_session(execution, tmp_path / "project")
    commands = []

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            self.root = root

        async def preflight(self, argv, cwd, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            commands.append(argv)
            assert (cwd / "guide.md").read_text() == "Current guide"
            await sink("stdout", b"checked the guide")
            return ProcessResult(exit_code, "completed", b"checked the guide", b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["fixture-check"])
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        assert "Complete this one admitted assignment" not in json.dumps(payload["messages"][0])
        if calls == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Current guide"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("command-check"))
    run = await runs.get(accepted.id)
    tasks = await AgentTaskRepository(runs.database, run.development_id).list()
    assert len(commands) == 1
    assert len(tasks) == 1 and tasks[0].command_check["executor"] == "command"
    assert tasks[0].result["structured_result"]["status"] == (
        "passed" if exit_code == 0 else "failed"
    )
    assert tasks[0].result["structured_result"]["process_ids"]
    assert run.status == "succeeded"
    assert not run.pending_input_ids
