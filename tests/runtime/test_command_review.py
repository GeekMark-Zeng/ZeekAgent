"""Snapshot execution retains command approval policy and exact reviewed identities."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, workspace_session
from tests.runtime.test_shell_tools import approve
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_review import (
    review_scoped_command,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.approvals import (
    ApprovalService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.adapters.engines.runtime.execution.internal.application.approval_editing import (
    EditableToolReview,
    editable_review,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.adapters.processes.internal.integrations.native_process import (
    ProcessResult,
)
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.tool_permissions import ToolPermissionSettings, ToolPermissionSnapshot


@pytest.mark.parametrize("write_paths", [[], ["file.txt"]])
async def test_snapshot_command_waits_for_review_before_starting_a_process(
    execution, tmp_path, monkeypatch, write_paths
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.scoped_commands as module

    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    launched = []

    class Executor:
        def __init__(self, *args, **kwargs):
            pass

        async def preflight(self, *args, **kwargs):
            pass

        async def run(self, argv, cwd, sink, **kwargs):
            launched.append(argv)
            if write_paths:
                (cwd / "file.txt").write_text("approved output")
            return ProcessResult(0, "completed", b"approved", b"")

    monkeypatch.setattr(module, "WorkspaceExecutor", Executor)
    monkeypatch.setattr(module, "shell_command", lambda request: ["test-runner"])
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.execution.internal.configuration.session_permissions.tool_permissions",
        lambda level: ToolPermissionSnapshot(
            session=ToolPermissionSettings(automatic_level="workspace_readonly", max_level="full")
        ),
    )
    requests = install_transport(
        execution, [("run_shell", {"program": "test-runner", "write_paths": write_paths})]
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("review-private-command"))
    current = await runs.get(run.id)
    assert current.status == "waiting_approval", requests[-1]["messages"]
    assert not launched
    assert (Path(copy.root_path) / "file.txt").read_text() == "copy content"
    assert (
        await driver.processes.list_run(run.id, limit=10, cursor=None, snapshot_cursor=None)
    ).items == []
    approvals = ApprovalService(runs.database)
    approvals.on_resolution = RunContinuationService(runs, driver.connections.saver).queue_approval
    pending = await approvals.get(current.pending_approval_ids[0])
    assert pending.normalized_action["execution_scope"] == "command_snapshot"
    assert pending.normalized_action["arguments"]["write_paths"] == write_paths
    assert not pending.high_risk
    await approve(execution, approvals, pending)
    await driver.execute(await runs.claim("approved-private-command"))
    assert len(launched) == 1
    assert (await runs.get(run.id)).status == "succeeded"
    assert (Path(copy.root_path) / "file.txt").read_text() == (
        "approved output" if write_paths else "copy content"
    )


@pytest.mark.parametrize("reason", ["automatic", "existing", "edited", "unrelated-edit"])
async def test_scoped_command_preserves_prior_reviews_and_does_not_invent_new_ones(
    execution, monkeypatch, reason
):
    runs, driver, session_id, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    await accept(runs, session_id)
    run = await runs.claim("review-policy")
    journal = ExecutionJournal(runs.database)
    invocation = await journal.begin_invocation(run.id, run.generation, "review-invocation")
    arguments = {"program": "test-runner", "write_paths": []}
    operation = await driver.processes.operations.register(
        "review-command",
        {"tool": "run_shell", "execution_scope": "command_snapshot", "arguments": arguments},
        {"path": "."},
        ExecutionContext(mode="trusted_local"),
        run_id=run.id,
        generation=run.generation,
        invocation_id=invocation.id,
    )
    if reason == "existing":
        await ApprovalService(runs.database).request(operation.id, high_risk=False)
    tools = SimpleNamespace(
        resolver=ModelResolver(runs.database, driver.settings),
        run=run,
        frozen=ToolPermissionSnapshot(),
        journal=journal,
        observer=SimpleNamespace(invocation_id=invocation.id),
    )
    review = AsyncMock()
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_review.review_operation",
        review,
    )
    token = editable_review.set(
        EditableToolReview(
            run_id=run.id if reason == "edited" else "another-run",
            invocation_id=invocation.id,
            tool_name="run_shell",
            arguments=arguments,
            schema={"type": "object"},
            edited_from="previous-review",
        )
        if reason in {"edited", "unrelated-edit"}
        else None
    )
    try:
        await review_scoped_command(tools, operation)
    finally:
        editable_review.reset(token)
    if reason in {"existing", "edited"}:
        review.assert_awaited_once()
        assert review.await_args.args[1] == operation
        assert review.await_args.kwargs == {"high_risk": False}
    else:
        review.assert_not_awaited()
