"""Workspace command permission remains usable without granting host execution."""

import json
import sys
from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from tests.runtime.test_session_permissions import set_permission
from tests.runtime.test_shell_tools import approve, python_command
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.shell_tools import ShellTools
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal


@pytest.fixture(autouse=True)
async def approval_identity(execution):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()


async def test_workspace_permission_advertises_scoped_shell_and_explicit_escalation(
    execution, tmp_path
):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    run = await accept(runs, session)
    await driver.execute(await runs.claim("workspace-capability"))
    assert (await runs.get(run.id)).status == "succeeded"
    tools = {tool["function"]["name"]: tool["function"] for tool in requests[0]["tools"]}
    assert "run_shell" in tools
    assert "sandbox_permissions" in tools["run_shell"]["parameters"]["properties"]
    instructions = json.dumps(requests[0]["messages"][0]["content"])
    assert "require_escalated" in instructions
    assert "workspace_full only authorizes workspace file tools" not in instructions


async def test_workspace_command_executes_without_approval_and_cannot_write_outside(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged")
    code = (
        "from pathlib import Path; Path('generated.txt').write_text('inside'); "
        f"Path({str(outside)!r}).write_text('outside')"
    )
    install_transport(execution, [("run_shell", {"program": sys.executable, "argv": ["-c", code]})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("workspace-command"))
    final = await runs.get(run.id)
    assert final.status == "succeeded"
    copy, *_ = await services(execution, session)
    assert (Path(copy.root_path) / "generated.txt").read_text() == "inside"
    assert outside.read_text() == "unchanged"
    page = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    assert len(page.items) == 1 and page.items[0]["exit_code"] != 0
    approvals = await ApprovalService(runs.database).list(
        run_id=run.id, job_id=None, status=None, limit=10, cursor=None, snapshot_cursor=None
    )
    assert approvals.items == []


@pytest.mark.parametrize("external_cwd", [False, True])
async def test_host_access_requires_exact_command_approval_and_preserves_session_scope(
    execution, tmp_path, external_cwd
):
    runs, driver, *_ = execution
    resources = ResourceService(runs.database)
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(resources, session, "workspace_full")
    marker = tmp_path / "approved.txt"
    args = {"command": python_command(f"from pathlib import Path; Path({str(marker)!r}).touch()")}
    if external_cwd:
        args["cwd"] = str(tmp_path)
    else:
        args.update(
            sandbox_permissions="require_escalated", justification="Write the named marker."
        )
    requests = install_transport(execution, [("run_shell", args)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("host-command"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", [
        message for message in requests[-1]["messages"] if message["role"] == "tool"
    ]
    assert not marker.exists()
    service = ApprovalService(runs.database)
    service.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    approval = await service.get(current.pending_approval_ids[0])
    assert approval.normalized_action["arguments"]["command"] == args["command"]
    assert approval.normalized_action["execution_scope"] == "native"
    await approve(execution, service, approval)
    await driver.execute(await runs.claim("approved-host-command"))
    assert marker.exists()
    assert (await runs.get(run.id)).status == "succeeded"
    assert (await resources.get_session(session)).permission_level == "workspace_full"


async def test_replaced_directory_cannot_reuse_a_pending_command_approval(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    cwd = tmp_path / "external"
    cwd.mkdir()
    args = {
        "command": python_command("from pathlib import Path; Path('marker').touch()"),
        "cwd": str(cwd),
    }
    requests = install_transport(execution, [("run_shell", args)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("pending-target"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", [
        message for message in requests[-1]["messages"] if message["role"] == "tool"
    ]
    service = ApprovalService(runs.database)
    service.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    approval = await service.get(current.pending_approval_ids[0])
    previous = tmp_path / "previous"
    assert cwd.resolve().parent == previous.resolve().parent == tmp_path.resolve()
    cwd.rename(previous)
    cwd.mkdir()
    await approve(execution, service, approval)
    await driver.execute(await runs.claim("replaced-target"))
    assert not (cwd / "marker").exists() and not (previous / "marker").exists()
    assert "saved command changed" in json.dumps(requests[-1]["messages"])
    assert (
        await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    ).items == []


async def test_unavailable_boundary_fails_before_effect_admission(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")

    async def unavailable(*args, **kwargs):
        raise OSError("The backend is unavailable.")

    monkeypatch.setattr(
        "zeekagent.adapters.processes.internal.integrations.workspace_process.WorkspaceExecutor.preflight",
        unavailable,
    )
    requests = install_transport(execution, [("run_shell", {"command": "echo never"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("unavailable-boundary"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []
    assert "No command was started" in json.dumps(requests[-1]["messages"])
    assert "require_escalated" in json.dumps(requests[-1]["messages"])


async def test_completed_workspace_command_replays_after_executor_becomes_unavailable(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(ResourceService(runs.database), session, "workspace_full")
    await accept(runs, session)
    run = await runs.claim("workspace-replay")
    from tests.runtime.test_task_constraint_lifecycle import resolve_initial

    await resolve_initial(runs, run)
    journal = ExecutionJournal(runs.database)
    invocation = await journal.begin_invocation(run.id, run.generation, "shell-replay")
    attempt = await journal.begin_attempt(invocation.id, "shell-attempt", kind="tool")
    copy, *_ = await services(execution, session)
    root = Path(copy.root_path)
    shell = ShellTools(
        driver.processes, driver.settings, run, await runs.configuration(run.id), invocation.id
    )
    arguments = {
        "program": sys.executable,
        "argv": [
            "-c",
            "from pathlib import Path; Path('result.txt').write_text('original'); print('done')",
        ],
    }
    files = ReadOnlyFiles(root)
    result = await shell.execute(
        arguments, copy, files, FileMutationCall("one-command", attempt_id=attempt.id)
    )
    assert result["exit_code"] == 0
    (root / "result.txt").write_text("later user edit")

    async def unavailable(*args, **kwargs):
        raise OSError("The executor was removed after successful completion.")

    monkeypatch.setattr(
        "zeekagent.adapters.processes.internal.integrations.workspace_process.WorkspaceExecutor.preflight",
        unavailable,
    )
    replay = await shell.execute(
        arguments, copy, files, FileMutationCall("one-command", attempt_id=attempt.id)
    )
    assert replay == result
    assert (root / "result.txt").read_text() == "later user edit"
    assert len(await effect_rows(runs, run.id)) == 1
    processes = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    assert len(processes.items) == 1


@pytest.mark.parametrize(
    "initial,updated", [("workspace_full", "full"), ("full", "workspace_full")]
)
async def test_permission_change_before_launch_keeps_the_original_safe_boundary(
    execution, tmp_path, monkeypatch, initial, updated
):
    runs, driver, *_ = execution
    resources = ResourceService(runs.database)
    session = await workspace_session(execution, tmp_path / "project")
    await set_permission(resources, session, initial)
    outside = tmp_path / "outside.txt"
    outside.write_text("unchanged")
    command = (
        "from pathlib import Path; Path('inside.txt').write_text('inside'); "
        f"Path({str(outside)!r}).write_text('outside')"
    )
    launch = driver.processes.launch

    async def change_permission(*args, **kwargs):
        await set_permission(resources, session, updated)
        return await launch(*args, **kwargs)

    monkeypatch.setattr(driver.processes, "launch", change_permission)
    install_transport(
        execution, [("run_shell", {"program": sys.executable, "argv": ["-c", command]})]
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("permission-boundary"))
    copy, *_ = await services(execution, session)
    assert outside.read_text() == "unchanged"
    if initial == "workspace_full":
        assert (Path(copy.root_path) / "inside.txt").read_text() == "inside"
        page = await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
        assert page.items[0]["termination_reason"] == "completed"
    else:
        assert not (Path(copy.root_path) / "inside.txt").exists()
