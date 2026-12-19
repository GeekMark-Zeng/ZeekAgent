"""Restart reports interrupted children truthfully without discarding progress or ownership."""

import pytest

from tests.api.test_execution import app as app
from tests.api.test_execution import execution as execution
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.development_repository import admit_development
from zeekagent.adapters.storage.internal.persistence.file_ownership import claim_files, records
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.operations import ExecutionContext
from zeekagent.service.internal.application.execution_recovery import ExecutionRecovery


@pytest.mark.parametrize("unknown_effect", [False, True])
@pytest.mark.parametrize("verification", [False, True])
@pytest.mark.parametrize("cancelling", [False, True])
async def test_paused_parent_restart_retains_child_progress_without_claiming_live_execution(
    app, execution, tmp_path, unknown_effect, verification, cancelling
):
    run, journal, parent, _ = execution
    async with journal.database.transaction() as transaction:
        development = await admit_development(
            transaction.connection,
            session_id=run.session_id,
            run_id=run.id,
        )
    development_id = development.development_id
    repository = AgentTaskRepository(journal.database, development_id)
    root = tmp_path / "project"
    root.mkdir()
    target = root / "result.txt"
    target.write_text("Completed work", encoding="utf-8")
    child = await journal.begin_invocation(
        run.id, run.generation, "child", kind="subagent", parent_id=parent.id
    )
    await journal.begin_attempt(child.id, "interrupted-model", kind="model")
    task = await repository.create(
        "assignment",
        AgentTaskContract(
            task="Check the delivered result" if verification else "Create result.txt",
            acceptance_criteria=["The result is verified"],
            writable_paths=[] if verification else ["result.txt"],
            title="Focused task",
            purpose="verification" if verification else "implementation",
        ),
        run.id,
        run.generation,
        managed_by="verification" if verification else "coordinator",
        baseline_snapshot_id="original-baseline",
    )
    if not verification:
        async with journal.database.transaction() as transaction:
            await claim_files(transaction.connection, development_id, task.id, root, ["result.txt"])
    leases = TaskLeaseStore(journal.database, "old-worker")
    lease = await leases.acquire(task.id)
    assert lease is not None
    task = await repository.change(
        task.id,
        task.revision,
        status="cancelling" if cancelling else "running",
        invocation_id=child.id,
        execution_epoch=1,
        result={"retained_evidence": "original-receipt"},
    )
    operation = None
    if unknown_effect:
        operation = await app.state.operations.register(
            "uncertain-write",
            {"tool": "write_file"},
            {"path": "result.txt"},
            ExecutionContext(mode="trusted_local"),
            run_id=run.id,
            generation=run.generation,
            invocation_id=child.id,
        )
        await app.state.operations.record_start(operation.id, operation.version)
        await app.state.operations.recover()
    await app.state.runs.set_waiting(run.id, run.generation, "paused", "Runtime limit reached.")
    async with journal.database.engine.connect() as connection:
        before = await records(connection, development_id, root)
    recovery = ExecutionRecovery(app.state.runs, app.state.connections.saver)
    await recovery.reconcile()
    retained = await repository.get(task.id)
    assert retained.status == (
        "unknown" if unknown_effect else "cancelled" if cancelling else "blocked"
    )
    assert retained.invocation_id == child.id
    assert retained.execution_epoch == 1
    assert retained.baseline_snapshot_id == "original-baseline"
    assert retained.result["retained_evidence"] == "original-receipt"
    assert retained.result["service_shutdown"] is True
    assert (await app.state.runs.get(run.id)).status == "paused"
    assert not await leases.valid(task.id, lease.token, live=False)
    assert target.read_text(encoding="utf-8") == "Completed work"
    if operation is not None:
        assert (await app.state.operations.get(operation.id)).status == "unknown"
    async with journal.database.engine.connect() as connection:
        assert await records(connection, development_id, root) == before
    await recovery.reconcile()
    assert await repository.get(task.id) == retained
