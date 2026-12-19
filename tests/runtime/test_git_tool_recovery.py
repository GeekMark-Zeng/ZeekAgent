"""Git tool receipts cannot hide a completed effect when durable result storage fails."""

from pathlib import Path

import pytest

from tests.persistence.test_workspace_capture import native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport
from tests.runtime.test_git_tools import git_session
from tests.runtime.test_git_write_tools import pending
from tests.runtime.test_shell_tools import approve
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.git_operations import (
    GitOperationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.langgraph.memory.internal.application.memories import MemoryService
from zeekagent.domain.run_resume import RunResume


@pytest.mark.parametrize("failure", ["receipt", "index"])
async def test_commit_result_storage_failure_requires_reconciliation(
    execution, tmp_path, monkeypatch, failure
):
    runs, driver, *_ = execution
    await MemoryService(runs.database, driver.connections.store).initialize()
    session = await git_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path)
    head = native(target, "rev-parse", "HEAD").decode().strip()
    requests = install_transport(
        execution,
        [
            (
                "git_commit",
                {
                    "branch": native(target, "branch", "--show-current").decode().strip(),
                    "expected_head": head,
                    "message": "One reviewed commit",
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("initial"))
    service, approval = await pending(execution, run)
    original = OperationService.record_result
    failed = False

    async def unavailable(self, lease, status, result):
        nonlocal failed
        if (
            status == "succeeded"
            and lease.operation.normalized_action.get("tool") == "git_commit"
            and not failed
        ):
            failed = True
            raise OSError("Simulated Git receipt storage failure")
        return await original(self, lease, status, result)

    original_index = GitOperationService.finish_index

    async def unavailable_index(self, payload, result):
        nonlocal failed
        if not failed:
            failed = True
            raise OSError("Simulated index finalization failure")
        return await original_index(self, payload, result)

    if failure == "receipt":
        monkeypatch.setattr(OperationService, "record_result", unavailable)
    else:
        monkeypatch.setattr(GitOperationService, "finish_index", unavailable_index)
    await approve(execution, service, approval)
    await driver.execute(await runs.claim("approved"))
    assert failed
    assert native(target, "rev-parse", "HEAD").decode().strip() != head
    stopped = await runs.get(run.id)
    assert stopped.status == "recovery_required"
    (operation,) = await effect_rows(runs, run.id)
    assert operation["status"] == ("unknown" if failure == "receipt" else "succeeded")
    assert len(requests) == 1
    if failure == "index":
        committed = native(target, "rev-parse", "HEAD")
        await RunContinuationService(runs, driver.connections.saver).resume(
            run.id,
            RunResume(
                expected_version=stopped.version,
                expected_generation=stopped.generation,
                action="continue",
                checkpoint_ref=stopped.checkpoint_ref,
            ),
            stopped.version,
            "complete-index",
        )
        await driver.execute(await runs.claim("finalize"))
        assert (await runs.get(run.id)).status == "succeeded"
        assert native(target, "rev-parse", "HEAD") == committed
        assert native(target, "status", "--porcelain") == b""
        assert len(requests) == 2
