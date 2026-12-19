"""Validation returns durable, version-pinned evidence and never widens command access."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.verification.validation_tools import ValidationInput
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    validate_receipts,
)
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.domain.verification import VerificationCheck, VerificationReport


@pytest.mark.parametrize(
    "extra",
    [
        {"background": True},
        {"sandbox_permissions": "require_escalated"},
        {"network_targets": ["example.com"]},
        {"timeout_seconds": 601},
    ],
)
def test_validation_input_does_not_accept_unbounded_execution_options(extra):
    with pytest.raises(ValidationError):
        ValidationInput.model_validate({"command": "test", **extra})


@pytest.mark.parametrize("restart_before_launch", [False, True])
async def test_validation_receipt_records_the_fixed_candidate_when_live_source_changes(
    execution, tmp_path, monkeypatch, restart_before_launch
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    original = tmp_path / "project"
    session = await workspace_session(execution, original)
    copy, _, _ = await services(execution, session)
    calls = []

    class FixedExecutor:
        def __init__(self, root, data_dir, *, read_only, denied_paths):
            assert read_only is True
            assert root != Path(copy.root_path)
            assert {Path(copy.root_path), original} <= set(denied_paths)
            self.root = root

        async def preflight(self, argv, cwd, *, timeout_seconds):
            assert cwd == self.root

        async def prepare_shell(self, argv, cwd, *, timeout_seconds):
            await self.preflight(argv, cwd, timeout_seconds=timeout_seconds)
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            calls.append(argv)
            (Path(copy.root_path) / "file.txt").write_text("later-live-input")
            data = (cwd / "file.txt").read_bytes()
            await sink("stdout", data)
            return ProcessResult(0, "completed", data, b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", FixedExecutor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    original_execute = module.ValidationTools.execute
    original_launch = driver.processes.launch
    first_launch = True

    async def interrupted_launch(*args, **kwargs):
        nonlocal first_launch
        if first_launch and restart_before_launch:
            first_launch = False
            (Path(copy.root_path) / "file.txt").write_text("changed-after-interruption")
            raise OSError("Simulated interruption before dispatch")
        return await original_launch(*args, **kwargs)

    async def resumed_tool(self, *args, **kwargs):
        if restart_before_launch:
            with pytest.raises(OSError, match="Simulated interruption"):
                await original_execute(self, *args, **kwargs)
        result = await original_execute(self, *args, **kwargs)
        assert await original_execute(self, *args, **kwargs) == result
        return result

    monkeypatch.setattr(driver.processes, "launch", interrupted_launch)
    monkeypatch.setattr(module.ValidationTools, "execute", resumed_tool)
    requests = install_transport(execution, [("run_validation", {"command": "check"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("validate"))
    assert (await runs.get(run.id)).status == "succeeded", requests[-1]
    assert len(calls) == 1
    (operation,) = await effect_rows(runs, run.id)
    action, receipt = operation["normalized_action"], operation["result"]
    assert action["tool"] == "run_validation"
    assert action["execution_scope"] == "readonly_snapshot"
    assert action["before_snapshot_id"] == action["after_snapshot_id"]
    assert receipt["before_snapshot_id"] == action["before_snapshot_id"]
    assert receipt["exit_code"] == 0
    _, output = await driver.processes.artifacts.content(receipt["stdout_artifact_id"])
    assert output == b"copy content"
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    result = json.loads(tool["content"])
    assert result["validation_snapshot_id"] == action["before_snapshot_id"]
    assert result["validation_snapshot_digest"] == action["snapshot_digest"]
    assert result["process_id"] == receipt["process_id"]
    assert result["assertion_support"]["kind"] == "receipt_only"
    assert not driver.processes.active
    report = VerificationReport(
        status="passed",
        summary="The selected test passed.",
        findings=[],
        affected_paths=[],
        dependency_paths=["file.txt"],
        process_ids=[receipt["process_id"]],
    )
    check = VerificationCheck(
        name="fixed-input-test",
        stage="test",
        instructions="Run the selected check.",
        requires_process=True,
    )
    for digest, status in [
        (action["snapshot_digest"], "passed"),
        ("sha256:" + "0" * 64, "blocked"),
        (None, "blocked"),
    ]:
        verified, evidence = await validate_receipts(
            runs.database,
            report,
            check,
            run_id=run.id,
            generation=run.generation,
            invocation_id=operation["invocation_id"],
            expected_snapshot_digest=digest,
        )
        assert verified.status == status
        if status == "blocked":
            assert evidence == []


async def test_unsupported_validation_backend_returns_blocker_without_starting_process(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    requests = install_transport(execution, [("run_validation", {"command": "check"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("unsupported-validation"))
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    assert "host execution is not a fallback" in tool["content"]
    assert await effect_rows(runs, run.id) == []
    page = await driver.processes.list_run(run.id, limit=50, cursor=None, snapshot_cursor=None)
    assert page.items == []


async def test_model_does_not_advertise_validation_without_its_isolation_backend(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_access as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    monkeypatch.setattr(module, "validation_platform", "linux", raising=False)
    requests = install_transport(execution, [("read_file", {"path": "file.txt"})])
    await accept(runs, session)
    await driver.execute(await runs.claim("validation-capabilities"))
    tools = {item["function"]["name"] for item in requests[0]["tools"]}
    assert "run_validation" not in tools
    assert "run_shell" in tools
    assert "after all active writers settle" in json.dumps(requests[0]["messages"])
