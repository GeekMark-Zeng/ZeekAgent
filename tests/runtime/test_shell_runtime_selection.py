"""Interpreter selection is sealed into effect identity and never repeated on replay."""

import sys
from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, resolve_file_scope, services
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_session_permissions import set_permission
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import (
    ShellTools,
    container_command,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.processes.internal.integrations.native_process import (
    NativeExecutor,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.domain.processes import ShellInput


def test_container_program_uses_argv_without_host_resolution_or_shell():
    request = ShellInput(program="node", argv=["-e", "console.log('literal && $value')"])
    assert container_command(request) == ["node", "-e", "console.log('literal && $value')"]


@pytest.mark.parametrize("interrupt", [False, True])
async def test_selected_runtime_is_pinned_for_retry_and_receipt_replay(
    execution, tmp_path, monkeypatch, interrupt
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    await accept(runs, session)
    run = await runs.claim("runtime-selection")
    await resolve_file_scope(runs, run)
    journal = ExecutionJournal(runs.database)
    invocation = await journal.begin_invocation(run.id, run.generation, "runtime-selection")
    attempt = await journal.begin_attempt(invocation.id, "runtime-selection-tool", kind="tool")
    copy, *_ = await services(execution, session)
    files = ReadOnlyFiles(Path(copy.root_path))
    selected = [str(Path(sys.base_prefix) / "python.exe"), "-c", "print('selected-runtime')"]
    selections, probes = [], []

    class Executor(NativeExecutor):
        def __init__(self, *args, **kwargs):
            pass

        async def prepare_shell(self, argv, cwd, **kwargs):
            selections.append(argv)
            return selected

        async def preflight(self, argv, cwd, **kwargs):
            probes.append(argv)

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["first-unavailable-shell"])
    shell = ShellTools(
        driver.processes, driver.settings, run, await runs.configuration(run.id), invocation.id
    )
    arguments = {"command": "print in the selected runtime"}
    call = FileMutationCall("selected-runtime", attempt_id=attempt.id)
    launch = driver.processes.launch
    if interrupt:

        async def interrupted(*args, **kwargs):
            raise OSError("Interrupted before dispatch")

        monkeypatch.setattr(driver.processes, "launch", interrupted)
        with pytest.raises(OSError, match="Interrupted before dispatch"):
            await shell.execute(arguments, copy, files, call)
        monkeypatch.setattr(driver.processes, "launch", launch)

        def no_resolution(request):
            raise AssertionError("A pending command must keep its saved runtime.")

        monkeypatch.setattr(module, "shell_command", no_resolution)
    result = await shell.execute(arguments, copy, files, call)
    assert result["stdout"].strip() == "selected-runtime"

    def unavailable(request):
        raise AssertionError("A receipt replay must not resolve a runtime.")

    async def no_probe(*args, **kwargs):
        raise AssertionError("A receipt replay must not start a runtime probe.")

    monkeypatch.setattr(module, "shell_command", unavailable)
    monkeypatch.setattr(Executor, "preflight", no_probe)
    monkeypatch.setattr(Executor, "prepare_shell", no_probe)
    assert await shell.execute(arguments, copy, files, call) == result
    assert len(selections) == 1
    assert probes == ([selected] if interrupt else [])
    (operation,) = await effect_rows(runs, run.id)
    assert operation["normalized_action"]["argv"] == selected
    processes = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    assert len(processes.items) == 1
