"""Native agent Git queries remain read-only, scoped, durable, and versioned."""

import json
import os
from pathlib import Path

import pytest

from tests.persistence.test_workspace_capture import init_git, native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate


async def git_session(execution, root):
    runs, driver, *_ = execution
    root.mkdir()
    init_git(root)
    (root / "file.txt").write_bytes(b"committed\n")
    native(root, "add", ".")
    native(root, "commit", "-m", "Project history")
    (root / "file.txt").write_bytes(b"copy change\n")
    jobs = JobService(runs.database)
    copies = WorkspaceFileService(
        runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
    )
    resources = ResourceService(runs.database, prepare_copy=copies.allocate)
    workspace = await resources.create_workspace(WorkspaceCreate(root_path=str(root)), "workspace")
    session = await resources.create_session(
        SessionCreate(
            workspace_id=workspace.body["id"],
            execution_mode="trusted_local",
        ),
        "git-session",
    )
    lease = await jobs.claim_next({"working_copy"})
    await jobs.finish(lease, "succeeded", result=await copies.execute(lease))
    (root / "file.txt").write_bytes(b"original later\n")
    return session.body["id"]


async def test_native_git_tools_read_workspace_and_preserve_tool_results(execution, tmp_path):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await git_session(execution, root)
    requests = install_transport(execution, [("git_status", {}), ("git_diff", {}), ("git_log", {})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    tool_messages = [item for item in await messages(runs, session) if item["role"] == "tool"]
    assert all(
        item["content_blocks"][0]["data"]["status"] == "success" for item in tool_messages
    ), [item["content_blocks"][0]["text"] for item in tool_messages]
    results = {
        item["content_blocks"][0]["tool_name"]: json.loads(item["content_blocks"][0]["text"])
        for item in await messages(runs, session)
        if item["role"] == "tool"
    }
    assert results["git_status"]["entries"] == [{"path": "file.txt", "status": " M"}]
    assert "+original later" in results["git_diff"]["diff"]
    assert "+copy change" not in results["git_diff"]["diff"]
    assert results["git_log"]["commits"][0]["subject"] == "Project history"
    assert await effect_rows(runs, run.id) == []
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "file.txt").read_bytes() == b"original later\n"
    assert (root / "file.txt").read_bytes() == b"original later\n"
    assert len([item for item in requests[-1]["messages"] if item["role"] == "tool"]) == 3


async def test_snapshot_copy_does_not_advertise_git_queries(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    requests = install_transport(execution, [("git_status", {})])
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert not {"git_status", "git_diff", "git_log"} & {
        item["function"]["name"] for item in requests[0]["tools"]
    }
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"


async def test_live_permission_revocation_blocks_git_query(execution, tmp_path):
    runs, driver, _, _, config_path, config = execution
    session = await git_session(execution, tmp_path / "project")

    agent_path = config_path.parent / "agents/zeekagent.yaml"
    agent_path.parent.mkdir(exist_ok=True)
    declaration = "name: zeekagent\ntype: main\nextends: builtin\ntools: "
    agent_path.write_text(declaration + "[git_status]\n")

    def revoke():
        agent_path.write_text(declaration + "[read_file]\n")

    install_transport(execution, [("git_status", {})], revoke)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "error"
    assert "does not allow" in tool["content_blocks"][0]["text"]


@pytest.mark.skipif(os.name != "nt", reason="Windows Git long-path behavior")
async def test_git_status_keeps_files_beyond_the_windows_legacy_path_limit(execution, tmp_path):
    runs, driver, *_ = execution
    session = await git_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    name = "long-file-" + "x" * 220 + ".txt"
    target = Path(copy.root_path) / name
    assert len(str(target)) > 260
    target.write_bytes(b"visible beyond MAX_PATH")
    install_transport(execution, [("git_status", {})])
    await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    tool = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert tool["content_blocks"][0]["data"]["status"] == "success", tool["content_blocks"][0][
        "text"
    ]
    result = json.loads(tool["content_blocks"][0]["text"])
    assert {"path": name, "status": "??"} in result["entries"]
