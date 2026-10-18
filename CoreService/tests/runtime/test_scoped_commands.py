"""Scoped commands operate on private copies and replay durable receipts."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.integrations.native_process import ProcessResult
from zeekagent.persistence.file_ownership import claim_files
from zeekagent.runtime.pipeline_snapshots import PipelineSnapshots


async def test_partial_command_rejects_an_excluded_script_before_process_dispatch(
    execution, tmp_path, monkeypatch
):
    import zeekagent.runtime.scoped_commands as module

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root, "ultrabuild")

    async def partial(tools, **kwargs):
        value = await module.candidate_snapshot(tools, lock_held=True)
        return {**value, "integrated": False, "excluded_task_ids": ["developer-sprites"]}

    monkeypatch.setattr(module, "stable_main_snapshot", partial)
    monkeypatch.setattr(module.WorkspaceExecutor, "preflight", AsyncMock())
    dispatch = AsyncMock(side_effect=AssertionError("Missing input must not start a process"))
    monkeypatch.setattr(driver.processes, "launch", dispatch)
    requests = install_transport(
        execution,
        [
            (
                "run_shell",
                {"program": "node", "argv": ["--check", "js/sprites.js"], "write_paths": []},
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("missing-command-input"))
    dispatch.assert_not_awaited()
    tool = next(value for value in requests[-1]["messages"] if value["role"] == "tool")
    assert "command_inputs_unavailable" in tool["content"]
    assert "js/sprites.js" in tool["content"]
    assert await effect_rows(runs, run.id) == []


@pytest.mark.parametrize("write_paths", [[], ["file.txt"]])
async def test_scoped_command_isolates_effects_and_replays_without_execution(
    execution, tmp_path, monkeypatch, write_paths
):
    import zeekagent.runtime.scoped_commands as module

    runs, driver, *_ = execution
    original = tmp_path / "project"
    session = await workspace_session(execution, original, "ultrabuild")
    copy, _, _ = await services(execution, session)
    invocations = []

    class Executor:
        def __init__(self, root, data_dir, *, read_only, snapshot, denied_paths):
            assert not read_only
            assert snapshot
            assert root != Path(copy.root_path)
            assert {original, Path(copy.root_path)} <= set(denied_paths)

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            invocations.append(argv)
            assert (cwd / "file.txt").read_text() == "copy content"
            (cwd / "file.txt").write_text("generated content")
            if not write_paths:
                (cwd / "scratch.log").write_text("discard this")
            await sink("stdout", b"done")
            return ProcessResult(0, "completed", b"done", b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", *request.argv])
    execute = module.ScopedCommandTools.execute

    async def replay(self, *args, **kwargs):
        result = await execute(self, *args, **kwargs)
        if write_paths:
            async with runs.database.transaction() as transaction:
                await claim_files(
                    transaction.connection,
                    self.tools.configuration.development_id,
                    "later-developer",
                    Path(copy.root_path),
                    write_paths,
                )
        assert await execute(self, *args, **kwargs) == result
        return result

    monkeypatch.setattr(module.ScopedCommandTools, "execute", replay)
    requests = install_transport(
        execution, [("run_shell", {"program": "test-runner", "write_paths": write_paths})]
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("scoped-command"))
    assert len(invocations) == 1, requests[-1]
    assert (Path(copy.root_path) / "file.txt").read_text() == (
        "generated content" if write_paths else "copy content"
    )
    assert not (Path(copy.root_path) / "scratch.log").exists()
    operations = await effect_rows(runs, run.id)
    command = next(row for row in operations if row["normalized_action"]["tool"] == "run_shell")
    assert command["normalized_action"]["execution_scope"] == "command_snapshot"
    tool = next(message for message in requests[-1]["messages"] if message["role"] == "tool")
    result = json.loads(tool["content"])
    assert result["execution_scope"] == "command_snapshot"
    assert result["published_paths"] == write_paths
    assert not driver.processes.active


async def test_private_command_does_not_block_live_file_writes(execution, tmp_path, monkeypatch):
    import zeekagent.runtime.scoped_commands as module
    from tests.runtime.test_validation_parallelism import independent_write

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    entered, release = asyncio.Event(), asyncio.Event()
    captured = []
    execute = module.ScopedCommandTools.execute

    async def capture(self, *args, **kwargs):
        captured.append(self.tools)
        return await execute(self, *args, **kwargs)

    class Executor:
        def __init__(self, *args, **kwargs):
            pass

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, *, started, **kwargs):
            await started(100)
            entered.set()
            await release.wait()
            return ProcessResult(0, "completed", b"", b"")

    monkeypatch.setattr(module.ScopedCommandTools, "execute", capture)
    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner"])
    install_transport(execution, [("run_shell", {"program": "test-runner", "write_paths": []})])
    await accept(runs, session)
    worker = asyncio.create_task(driver.execute(await runs.claim("private-concurrency")))
    await asyncio.wait_for(entered.wait(), 10)
    try:
        receipt = await asyncio.wait_for(independent_write(captured[0]), 3)
        assert receipt["path"] == "independent.txt"
        snapshot = await asyncio.wait_for(PipelineSnapshots(captured[0]).capture(fenced=True), 3)
        assert snapshot is not None
        assert not release.is_set()
    finally:
        release.set()
        await worker


async def test_failed_command_never_publishes_modified_files(execution, tmp_path, monkeypatch):
    import zeekagent.runtime.scoped_commands as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project", "ultrabuild")
    copy, _, _ = await services(execution, session)

    class Executor:
        def __init__(self, *args, **kwargs):
            pass

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            (cwd / "file.txt").write_text("incomplete output")
            return ProcessResult(1, "completed", b"", b"failed")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner"])
    install_transport(
        execution, [("run_shell", {"program": "test-runner", "write_paths": ["file.txt"]})]
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("private-failure"))
    assert (Path(copy.root_path) / "file.txt").read_text() == "copy content"
    operations = await effect_rows(runs, run.id)
    assert len(operations) == 1
    assert operations[0]["result"]["exit_code"] == 1


async def test_explicit_main_output_includes_its_ignored_existing_input(
    execution, tmp_path, monkeypatch
):
    import zeekagent.runtime.scoped_commands as module

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root, "ultrabuild")
    (root / ".cache").mkdir()
    target = root / ".cache" / "source.txt"
    target.write_text("old ignored source")
    observed = []

    class Executor:
        def __init__(self, *args, **kwargs):
            pass

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            private = cwd / ".cache" / "source.txt"
            observed.append(private.read_text() if private.exists() else None)
            private.parent.mkdir(exist_ok=True)
            private.write_text("new ignored source")
            return ProcessResult(0, "completed", b"", b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner"])
    install_transport(
        execution, [("run_shell", {"program": "test-runner", "write_paths": [".cache/source.txt"]})]
    )
    await accept(runs, session)
    await driver.execute(await runs.claim("explicit-ignored-input"))
    assert observed == ["old ignored source"]
    assert target.read_text() == "new ignored source"
