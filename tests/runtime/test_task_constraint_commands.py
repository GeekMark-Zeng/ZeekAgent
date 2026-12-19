"""Partial scopes reject host commands and recheck isolated output before publication."""

from pathlib import Path

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream, with_steering
from tests.runtime.test_task_constraints import is_scope_request, scope_decision
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.domain.runs import RunInputCreate, TurnCreate


@pytest.mark.parametrize("tighten_before_publication", [False, True])
async def test_partial_scope_requires_isolation_and_checks_latest_publication_scope(
    execution,
    tmp_path,
    monkeypatch,
    tighten_before_publication,
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.scoped_commands as module

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    launches = []
    calls = analyses = 0
    run_id = ""

    class Executor:
        def __init__(self, root, data_dir, *, read_only, snapshot, denied_paths):
            assert snapshot and not read_only
            assert Path(root) not in denied_paths

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            launches.append(cwd)
            assert cwd != root
            await kwargs["started"](123)
            if tighten_before_publication:
                current = await runs.get(run_id)
                await RunInputService(runs.database).submit(
                    run_id,
                    RunInputCreate(
                        kind="steer",
                        expected_generation=current.generation,
                        input={
                            "content_blocks": [{"type": "text", "text": "Do not modify files."}]
                        },
                    ),
                    current.version,
                    "command-scope-change",
                )
            (cwd / "file.txt").write_text("private output")
            return ProcessResult(0, "completed", b"done", b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["scope-test"])

    async def respond(payload):
        nonlocal calls, analyses
        if is_scope_request(payload):
            analyses += 1
            return (
                json_stream(
                    scope_decision(
                        evidence="Only modify file.txt.",
                        allow=[{"kind": "file", "path": "file.txt", "operations": ["write"]}],
                    )
                )
                if analyses == 1
                else json_stream(
                    with_steering(payload, scope_decision(evidence="Do not modify files."))
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("run_shell", {"program": "scope-test"}),
                    ("run_shell", {"program": "scope-test", "write_paths": ["file.txt"]}),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Only modify file.txt."}]}),
        "partial-command",
    )
    run_id = accepted.body["run_id"]
    await driver.execute(await runs.claim("scope-command"))
    assert (await runs.get(run_id)).status == "succeeded"
    assert len(launches) == 1
    assert (root / "file.txt").read_text() == (
        "copy content" if tighten_before_publication else "private output"
    )
