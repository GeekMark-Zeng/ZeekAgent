"""Agent tools operate on the authorized workspace and its current Git branch."""

import json

import pytest

from tests.persistence.test_workspace_capture import init_git, native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import install_transport, messages
from tests.runtime.test_git_write_tools import pending
from tests.runtime.test_shell_tools import approve, python_command
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.domain.agents import AgentCreate
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate


async def session_in_workspace(execution, root):
    runs, driver, *_ = execution
    jobs = JobService(runs.database)
    files = WorkspaceFileService(
        runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
    )
    resources = ResourceService(runs.database, prepare_copy=files.allocate)
    workspace = await resources.create_workspace(WorkspaceCreate(root_path=str(root)), "workspace")
    session = await resources.create_session(
        SessionCreate(
            workspace_id=workspace.body["id"],
            execution_mode="trusted_local",
        ),
        "direct-session",
    )
    lease = await jobs.claim_next({"working_copy"})
    await jobs.finish(lease, "succeeded", result=await files.execute(lease))
    return session.body["id"]


@pytest.mark.parametrize("path", ["src/main.py", ".plan/task.md"])
async def test_agent_write_is_immediately_visible_in_original_workspace(execution, tmp_path, path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    root.mkdir()
    session = await session_in_workspace(execution, root)
    install_transport(execution, [("write_file", {"path": path, "content": "saved directly"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert (root / path).read_text() == "saved directly"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == "succeeded"
    assert operation["result"]["after_snapshot_id"]
    assert not (driver.settings.data_dir / "workspaces").exists()


async def test_reviewed_git_commit_uses_existing_workspace_branch(execution, tmp_path):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    (root / "file.txt").write_text("before")
    native(root, "add", ".")
    native(root, "commit", "-m", "Initial")
    head = native(root, "rev-parse", "HEAD").decode().strip()
    branch = native(root, "branch", "--show-current").decode().strip()
    worktrees = native(root, "worktree", "list", "--porcelain")
    session = await session_in_workspace(execution, root)
    assert native(root, "worktree", "list", "--porcelain") == worktrees
    (root / "file.txt").write_text("after")
    install_transport(
        execution,
        [
            (
                "git_commit",
                {"branch": branch, "expected_head": head, "message": "Reviewed workspace change"},
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    service, review = await pending(execution, run)
    assert review.target["root"] == str(root.resolve())
    await approve(execution, service, review, "approve")
    await driver.execute(await runs.claim("approved"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert native(root, "branch", "--show-current").decode().strip() == branch
    assert native(root, "show", "HEAD:file.txt") == b"after"
    assert native(root, "rev-parse", "HEAD").decode().strip() != head


async def test_approved_shell_uses_original_workspace_as_current_directory(execution, tmp_path):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    root = tmp_path / "project"
    root.mkdir()
    session = await session_in_workspace(execution, root)
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "permission": "full",
                },
            }
        ),
        "native-build",
    )
    host_input = tmp_path / "host-input.txt"
    host_input.write_text("approved input")
    command = python_command(
        f"from pathlib import Path; value = Path({str(host_input)!r}).read_text(); "
        'Path("shell-cwd.txt").write_text(str(Path.cwd())); '
        'Path("host-read.txt").write_text(value)'
    )
    install_transport(
        execution,
        [
            (
                "run_shell",
                {
                    "command": command,
                    "background": False,
                    "sandbox_permissions": "require_escalated",
                    "justification": "Read the test input outside the workspace.",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    service, review = await pending(execution, run)
    assert not (root / "shell-cwd.txt").exists()
    assert not (root / "host-read.txt").exists()
    await approve(execution, service, review, "approve")
    await driver.execute(await runs.claim("approved"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert (root / "shell-cwd.txt").read_text() == str(root.resolve())
    assert (root / "host-read.txt").read_text() == "approved input"


async def test_git_queries_read_original_repository_without_changing_its_index(execution, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    root.mkdir()
    init_git(root)
    (root / "file.txt").write_text("before")
    native(root, "add", ".")
    native(root, "commit", "-m", "Initial")
    session = await session_in_workspace(execution, root)
    branch = native(root, "branch", "--show-current").decode().strip()
    (root / "file.txt").write_text("after")
    index = (root / ".git/index").read_bytes()
    install_transport(execution, [("git_status", {}), ("git_diff", {}), ("git_log", {})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    tools = [
        item["content_blocks"][0]
        for item in await messages(runs, session)
        if item["role"] == "tool"
    ]
    assert len(tools) == 3
    assert all(item["data"]["status"] == "success" for item in tools), tools
    results = {item["tool_name"]: json.loads(item["text"]) for item in tools}
    assert results["git_status"]["branch"] == branch
    assert results["git_status"]["scope"] == "workspace"
    assert results["git_status"]["entries"] == [{"path": "file.txt", "status": " M"}]
    assert "+after" in results["git_diff"]["diff"]
    assert results["git_log"]["commits"][0]["subject"] == "Initial"
    assert (root / ".git/index").read_bytes() == index
