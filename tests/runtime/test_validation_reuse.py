"""Offer immutable main-agent validation evidence only to its matching final snapshot."""

from types import SimpleNamespace

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)


async def validation_run(
    execution,
    tmp_path,
    monkeypatch,
    *,
    input_paths=None,
    command="check",
    commands=None,
    exit_code=0,
    unittest_log=None,
):
    import zeekagent.adapters.engines.langgraph.verification.validation_tools as module

    runs, driver, *_ = execution
    # Keep the explicit fixture input when the test base is inside an ignored checkout path.
    driver.settings.working_copies.include = ["file.txt", "unrelated.txt"]
    if unittest_log is not None:
        driver.settings.working_copies.include.append("test_room.py")
    session = await workspace_session(execution, tmp_path / "project")
    captured = []
    original = module.ValidationTools.execute

    async def execute(self, *args, **kwargs):
        captured.append(self.tools)
        if unittest_log is not None:
            (self.tools.files.root / "test_room.py").write_text(
                "import unittest\nclass Rooms(unittest.TestCase):\n"
                "    def test_book(self): self.assertTrue(True)\n"
                "    def test_move(self): self.assertTrue(True)\n"
                "class Other(Rooms): pass\n"
            )
        if input_paths:
            (self.tools.files.root / "unrelated.txt").write_text("Unrelated input.")
        return await original(self, *args, **kwargs)

    class Executor:
        def __init__(self, root, data_dir, **kwargs):
            self.root = root

        async def preflight(self, argv, cwd, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            return argv

        async def run(self, argv, cwd, sink, **kwargs):
            if input_paths:
                assert not (cwd / "unrelated.txt").exists()
            content = (cwd / "file.txt").read_bytes()
            await sink("stdout", content)
            if unittest_log is not None:
                await sink("stderr", unittest_log)
            return ProcessResult(
                exit_code, "completed" if exit_code == 0 else "error", content, unittest_log or b""
            )

    monkeypatch.setattr(module.ValidationTools, "execute", execute)
    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner", request.command])
    if unittest_log is not None:
        monkeypatch.setattr(
            module, "shell_command", lambda request: ["python", "-m", "unittest", "-v"]
        )
    install_transport(
        execution,
        [
            (
                "run_validation",
                {
                    "command": requested_command,
                    **({"input_paths": input_paths} if input_paths else {}),
                },
            )
            for requested_command in commands or [command]
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("validation-reuse"))
    assert (await runs.get(run.id)).status == "succeeded"
    parent = captured[0]
    assert all(item is parent for item in captured)
    snapshot = await PipelineSnapshots(parent).capture()
    assert snapshot is not None
    return parent, snapshot


async def test_main_validation_is_offered_without_rerunning_the_fixed_input(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    offered = await reusable_processes(parent, snapshot)
    assert len(offered) == 1
    (candidate,) = offered.values()
    assert candidate["arguments"] == {
        "command": "check",
        "program": None,
        "argv": [],
        "cwd": ".",
        "shell": "default",
        "timeout_seconds": None,
    }
    assert candidate["stdout"] == "copy content"
    assert candidate["snapshot_digest"] == snapshot["digest"]
    assert candidate["exit_code"] == 0
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.verification.verification_reuse.environment_digest",
        lambda argv: "changed-runtime",
    )
    assert await reusable_processes(parent, snapshot) == {}


async def test_validation_reuse_rejects_changed_input_capture_scope_and_another_agent(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    assert await reusable_processes(parent, {**snapshot, "digest": "sha256:" + "0" * 64}) == {}
    assert await reusable_processes(parent, {**snapshot, "capture_config_digest": "changed"}) == {}
    parent.observer.invocation_id = "another-agent-invocation"
    assert await reusable_processes(parent, snapshot) == {}
