"""Real agent effects produce distinct fork boundaries and retain Git base metadata."""

from pathlib import Path

import pytest

from tests.persistence.test_workspace_capture import init_git, native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.application.agents import AgentService
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.fork_previews import ForkPreviewService
from zeekagent.application.forks import ForkService
from zeekagent.application.history import HistoryService
from zeekagent.application.jobs import JobService
from zeekagent.application.resources import ResourceService
from zeekagent.application.working_copies import WorkingCopyService
from zeekagent.domain.forks import ForkCreate, ForkPreviewCreate
from zeekagent.domain.resources import SessionCreate, WorkspaceCreate


@pytest.mark.parametrize("git", [False, True])
async def test_forks_before_and_after_native_write_restore_the_selected_file_states(
    execution, tmp_path, git
):
    runs, driver, *_ = execution
    original = tmp_path / "project"
    if git:
        original.mkdir()
        init_git(original)
        (original / "tracked.txt").write_text("base\n")
        native(original, "add", ".")
        native(original, "commit", "-m", "Base")
    if git:
        jobs = JobService(runs.database)
        copies = WorkingCopyService(
            runs.database, driver.settings, jobs, ArtifactService(runs.database, driver.settings)
        )
        resources = ResourceService(runs.database, prepare_copy=copies.allocate)
        workspace = await resources.create_workspace(
            WorkspaceCreate(root_path=str(original)), "workspace"
        )
        session = (
            await resources.create_session(
                SessionCreate(workspace_id=workspace.body["id"], execution_mode="trusted_local"),
                "git-session",
            )
        ).body["id"]
        lease = await jobs.claim_next({"working_copy"})
        await jobs.finish(lease, "succeeded", result=await copies.execute(lease))
    else:
        session = await workspace_session(execution, original)
    install_transport(execution, [("write_file", {"path": "generated.txt", "content": "new\n"})])
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("source"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    expected_head = native(original, "rev-parse", "HEAD") if git else None
    if git:
        (original / "tracked.txt").write_text("later commit\n")
        native(original, "add", ".")
        native(original, "commit", "-m", "Later original commit")
    source_copy, copies, jobs = await services(execution, session)
    messages = await HistoryService(runs.database).list_messages(
        session, role="assistant", invocation_id=None, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(messages.items) == 2
    previews = ForkPreviewService(
        runs.database, ArtifactService(runs.database, driver.settings), driver.settings.forks
    )
    forks = ForkService(runs.database, jobs, copies, AgentService(runs.database, driver.settings))
    children = []
    for index, message in enumerate(messages.items):
        preview = await previews.create(
            session,
            ForkPreviewCreate(
                message_id=message["id"], expected_message_version=message["version"]
            ),
            "preview-" + str(index),
        )
        value = preview.body
        assert value["file_snapshot_ref"] is not None
        await forks.create(
            session,
            ForkCreate(
                preview_id=value["id"],
                history_prefix_hash=value["history_prefix_hash"],
                file_snapshot_ref=value["file_snapshot_ref"],
            ),
            "fork-" + str(index),
        )
        lease = await jobs.claim_next({"fork"})
        result = await forks.execute(lease)
        await jobs.finish(lease, "succeeded", result=result)
        child = await copies.get(result.working_copy_id)
        children.append(child)
        assert child.kind == ("worktree" if git else "snapshot")
        assert (Path(child.root_path) / "generated.txt").exists() == bool(index)
        if git:
            assert native(Path(child.root_path), "rev-parse", "HEAD") == expected_head
    assert children[0].base_snapshot_id != children[1].base_snapshot_id
    assert (Path(source_copy.root_path) / "generated.txt").read_text() == "new\n"
    assert not (original / "generated.txt").exists()
    child_run = await accept(runs, children[-1].session_id, key="child-turn")
    await driver.execute(await runs.claim("child-worker"))
    assert (await runs.get(child_run.id)).status == "succeeded"
    assert child_run.thread_id != accepted.thread_id
    assert any(message["role"] == "tool" for message in execution[3][-1]["messages"])
