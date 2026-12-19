"""Read-only validation must not serialize unrelated source writes or snapshot admission."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.domain.errors import ServiceError


@asynccontextmanager
async def active_validation(execution, tmp_path, monkeypatch):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    entered, release = asyncio.Event(), asyncio.Event()
    captured = []
    original = module.ValidationTools.execute

    async def execute(self, *args, **kwargs):
        captured.append(self.tools)
        return await original(self, *args, **kwargs)

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            pass

        async def preflight(self, *args, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, *, started, **kwargs):
            await started(100)
            entered.set()
            await release.wait()
            return ProcessResult(0, "completed", b"verified", b"")

    monkeypatch.setattr(module.ValidationTools, "execute", execute)
    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    install_transport(execution, [("run_validation", {"command": "check"})])
    run = await accept(runs, session)
    worker = asyncio.create_task(driver.execute(await runs.claim("concurrent-validation")))
    await asyncio.wait_for(entered.wait(), 8)
    try:
        yield captured[0], driver, run, release
    finally:
        release.set()
        await worker


async def independent_write(parent):
    arguments = {"path": "independent.txt", "content": "independent work"}

    async def started():
        pass

    async with parent.file_lock:
        return await parent.mutations.execute(
            "write_file",
            arguments,
            await parent.copy(),
            FileMutationCall("independent-write", attempt_id=parent.observer.parent_attempt_id),
            CaptureControl(10),
            lambda: parent.authorize("write_file", arguments),
            started,
        )


async def test_source_write_succeeds_while_readonly_validation_remains_running(
    execution, tmp_path, monkeypatch
):
    async with active_validation(execution, tmp_path, monkeypatch) as (
        parent,
        driver,
        run,
        release,
    ):
        receipt = await independent_write(parent)
        assert receipt["path"] == "independent.txt"
        assert parent.files.target("independent.txt").read_text() == "independent work"
        assert not release.is_set()
        assert any(
            entry.run_id == run.id and not entry.task.done()
            for entry in driver.processes.active.values()
        )


@pytest.mark.parametrize("fenced", [False, True])
async def test_snapshot_admission_does_not_wait_for_readonly_validation(
    execution, tmp_path, monkeypatch, fenced
):
    async with active_validation(execution, tmp_path, monkeypatch) as (parent, _, _, release):
        capture = asyncio.create_task(PipelineSnapshots(parent).capture(fenced=fenced))
        try:
            done, _ = await asyncio.wait([capture], timeout=2)
            assert done, "Snapshot capture waited for a read-only command."
            assert capture.result() is not None
            assert not release.is_set()
        finally:
            release.set()
            await capture


async def test_unknown_validation_remains_a_write_barrier(execution, tmp_path, monkeypatch):
    async with active_validation(execution, tmp_path, monkeypatch) as (parent, driver, run, _):
        page = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
        process = page.items[0]
        await driver.processes.operations.quarantine(process["operation_id"])
        with pytest.raises(ServiceError):
            await independent_write(parent)
