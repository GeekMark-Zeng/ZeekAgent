"""Agent Git mutations preserve explicit review, copy ownership, and durable results."""

import json
from pathlib import Path

import pytest

from tests.persistence.test_workspace_capture import native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, messages
from tests.runtime.test_git_tools import git_session
from tests.runtime.test_shell_tools import approve
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService


async def test_git_mutations_are_not_registered_outside_the_write_scope(execution, tmp_path):
    runs, driver, *_ = execution
    session = await git_session(execution, tmp_path / "project")
    prepare = runs.prepare_configuration

    async def configuration(session, request):
        value = await prepare(session, request)
        return value.model_copy(update={"delegated_write_paths": ["file.txt"]})

    runs.prepare_configuration = configuration
    requests = install_transport(execution, [("git_status", {})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("scope"))
    assert (await runs.get(run.id)).status == "succeeded"
    tools = {item["function"]["name"] for item in requests[0]["tools"]}
    assert "git_status" in tools
    assert not tools.intersection({"git_commit", "git_push", "git_pull"})
    assert await effect_rows(runs, run.id) == []


async def pending(execution, run):
    runs, driver, *_ = execution
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", [
        block.get("text")
        for item in await messages(runs, current.session_id)
        if item["role"] == "tool"
        for block in item["content_blocks"]
    ]
    service = ApprovalService(runs.database)
    service.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    page = await service.list(
        run_id=run.id, job_id=None, status="pending", limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(page.items) == 1
    return service, page.items[0]


@pytest.mark.parametrize("outcome", ["approve", "reject", "revoke"])
async def test_commit_is_reviewed_before_updating_the_registered_workspace(
    execution, tmp_path, outcome
):
    runs, driver, _, _, config_path, config = execution
    root = tmp_path / "project"
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await git_session(execution, root)
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path)
    head = native(target, "rev-parse", "HEAD").decode().strip()
    branch = native(target, "branch", "--show-current").decode().strip()
    requests = install_transport(
        execution,
        [
            (
                "git_commit",
                {
                    "branch": branch,
                    "expected_head": head,
                    "message": "Reviewed agent commit",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("initial"))
    service, approval = await pending(execution, run)
    assert native(target, "rev-parse", "HEAD").decode().strip() == head
    assert approval.target["root"] == str(target)
    assert approval.normalized_action["prepared"]["tree"]
    if outcome == "revoke":
        from tests.runtime.test_session_permissions import set_permission
        from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
            ResourceService,
        )

        await set_permission(ResourceService(runs.database), session, "workspace_readonly")
    await approve(execution, service, approval, "reject" if outcome == "reject" else "approve")
    await driver.execute(await runs.claim("approved"))
    finished = await runs.get(run.id)
    assert finished.status == "succeeded", finished
    current = native(target, "rev-parse", "HEAD").decode().strip()
    if outcome == "approve":
        assert current != head
        assert native(target, "show", "HEAD:file.txt") == b"original later\n"
        assert native(target, "status", "--porcelain") == b""
        (operation,) = await effect_rows(runs, run.id)
        assert operation["status"] == "succeeded"
        result = json.loads(
            next(item["content"] for item in requests[-1]["messages"] if item["role"] == "tool")
        )
        assert result["head"] == current and result["operation_id"] == operation["id"]
    else:
        assert current == head
        result = next(item for item in await messages(runs, session) if item["role"] == "tool")
        assert result["content_blocks"][0]["data"]["status"] == "error"
    assert native(root, "rev-parse", "HEAD").decode().strip() == current
    assert (root / "file.txt").read_bytes() == b"original later\n"


@pytest.mark.parametrize(
    "action,scenario",
    [
        ("push", "ordinary"),
        ("pull", "ordinary"),
        ("push", "retarget"),
        ("push", "missing"),
    ],
)
async def test_remote_tools_review_observation_then_exact_mutation(
    execution, tmp_path, action, scenario
):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    root = tmp_path / "project"
    session = await git_session(execution, root)
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path)
    native(target, "reset", "--hard", "HEAD")
    head = native(target, "rev-parse", "HEAD").decode().strip()
    branch = native(target, "branch", "--show-current").decode().strip()
    remote = tmp_path / "remote"
    remote.mkdir()
    native(remote, "init", "--bare")
    native(root, "remote", "add", "controlled", str(remote))
    if scenario == "missing":
        native(root, "remote", "set-url", "controlled", str(tmp_path / "missing-remote"))
    if action == "pull":
        (root / "file.txt").write_bytes(b"remote addition\n")
        native(root, "add", "file.txt")
        native(root, "commit", "-m", "Remote addition")
        native(root, "push", "controlled", "HEAD:refs/heads/" + branch)
        native(root, "reset", "--hard", head)
    requests = install_transport(
        execution,
        [
            (
                "git_" + action,
                {
                    "branch": branch,
                    "expected_head": head,
                    "remote": "controlled",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("initial"))
    service, observation = await pending(execution, run)
    assert observation.normalized_action["phase"] == "read_remote_head"
    assert all(item["status"] == "not_started" for item in await effect_rows(runs, run.id))
    await approve(execution, service, observation)
    if scenario == "retarget":
        other = tmp_path / "other-remote"
        other.mkdir()
        native(other, "init", "--bare")
        native(root, "remote", "set-url", "controlled", str(other))
    await driver.execute(await runs.claim("observe"))
    if scenario == "missing":
        assert (await runs.get(run.id)).status == "succeeded"
        assert native(target, "rev-parse", "HEAD").decode().strip() == head
        assert native(remote, "for-each-ref") == b""
        (failed,) = await effect_rows(runs, run.id)
        assert failed["status"] == "failed"
        assert failed["normalized_action"]["phase"] == "read_remote_head"
        return
    if scenario == "retarget":
        assert (await runs.get(run.id)).status == "succeeded"
        assert native(remote, "for-each-ref") == native(other, "for-each-ref") == b""
        assert all(item["status"] == "not_started" for item in await effect_rows(runs, run.id))
        assert "remote target changed" in str(requests[-1]["messages"])
        return
    service, mutation = await pending(execution, run)
    observed_head = mutation.normalized_action["prepared"]["target"]["remote_head"]
    assert observed_head != "absent" if action == "pull" else observed_head == "absent"
    assert native(target, "rev-parse", "HEAD").decode().strip() == head
    await approve(execution, service, mutation)
    await driver.execute(await runs.claim("mutate"))
    finished = await runs.get(run.id)
    assert finished.status == "succeeded", finished
    remote_head = native(remote, "rev-parse", "refs/heads/" + branch).decode().strip()
    assert native(target, "rev-parse", "HEAD").decode().strip() == remote_head
    assert action != "pull" or (target / "file.txt").read_bytes() == b"remote addition\n"
    assert len(requests) == 2
    assert all(item["status"] == "succeeded" for item in await effect_rows(runs, run.id))
