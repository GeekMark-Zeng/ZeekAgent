"""Directory declarations close validation inputs and preserve their receipt identity."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.receipt_inputs import (
    closed_manifest,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.adapters.storage.internal.persistence.development_files import reserve_paths
from zeekagent.domain.file_snapshots import FileManifest, SnapshotFile


def test_directory_projection_preserves_empty_subdirectories_without_prefix_siblings():
    manifest = FileManifest(
        files=tuple(
            SnapshotFile(path=path, digest="sha256:" + "0" * 64, byte_length=0)
            for path in ("board/core.js", "board-old/other.js", "outside.txt")
        ),
        directories=("board", "board/empty", "board-old"),
    )
    selected = closed_manifest(manifest, ["board"])
    assert selected is not None
    assert [entry.path for entry in selected.files] == ["board/core.js"]
    assert selected.directories == ("board", "board/empty")


async def test_misspelled_input_scope_cannot_fall_back_to_the_full_snapshot(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner"])
    monkeypatch.setattr(module.WorkspaceExecutor, "preflight", AsyncMock())
    dispatch = AsyncMock(side_effect=AssertionError("An unclosed scope must not launch"))
    monkeypatch.setattr(driver.processes, "launch", dispatch)
    requests = install_transport(
        execution,
        [("run_validation", {"program": "test-runner", "input_paths": ["FILE.txt"]})],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("misspelled-validation"))
    dispatch.assert_not_awaited()
    assert (await runs.get(run.id)).status == "succeeded"
    assert "exact snapshot path spelling" in str(requests[-1]["messages"])


async def test_directory_validation_reuses_closed_inputs_beside_another_goals_files(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    driver.settings.working_copies.include = [
        "file.txt",
        "board/check.py",
        "board/new-check.py",
        "foreign.txt",
    ]
    session = await workspace_session(execution, tmp_path / "project")
    copy, *_ = await services(execution, session)
    root = Path(copy.root_path)
    (root / "foreign.txt").write_text("Foreign owner's progress.")
    async with runs.database.transaction() as transaction:
        await reserve_paths(
            transaction.connection, "foreign-goal", root, ["foreign.txt"], "foreign-worker"
        )
    captured = []
    executions = []
    original = module.ValidationTools.execute

    async def observe(self, *args, **kwargs):
        captured.append(self.tools)
        return await original(self, *args, **kwargs)

    class Executor:
        def __init__(self, root, *args, **kwargs):
            self.root = root

        async def preflight(self, *args, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            assert (self.root / "board/check.py").read_text() == "assert True\n"
            assert not (self.root / "file.txt").exists()
            assert not (self.root / "foreign.txt").exists()
            executions.append(argv)
            await sink("stdout", b"Board verified.")
            return ProcessResult(0, "completed", b"Board verified.", b"")

    monkeypatch.setattr(module.ValidationTools, "execute", observe)
    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    install_transport(
        execution,
        [
            ("write_file", {"path": "board/check.py", "content": "assert True\n"}),
            ("run_validation", {"command": "check", "input_paths": ["board"]}),
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("directory-validation"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(executions) == 1
    (parent,) = captured
    snapshots = PipelineSnapshots(parent)
    snapshot = await snapshots.capture()
    assert snapshot is not None
    offered = await reusable_processes(parent, snapshot)
    assert len(offered) == 1
    (receipt,) = offered.values()
    assert receipt["stdout"] == "Board verified."

    (root / "file.txt").write_text("Unrelated change.")
    snapshot = await snapshots.capture()
    assert await reusable_processes(parent, snapshot)
    (root / "board/new-check.py").write_text("assert False\n")
    snapshot = await snapshots.capture()
    assert await reusable_processes(parent, snapshot) == {}
    assert len(executions) == 1
    assert (root / "foreign.txt").read_text() == "Foreign owner's progress."
