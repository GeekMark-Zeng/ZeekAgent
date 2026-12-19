"""Verification recovery requires changed conditions or a reconciled cancelled worker."""

import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import insert

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_check_recovery import (
    MAX_CHECK_ATTEMPTS,
    recovery_context,
    retryable_check,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import prepare_binding
from zeekagent.adapters.engines.langgraph.verification.validation_failures import (
    environment_digest,
    unavailable,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_repository import save_run
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.module_pipeline_state import ModuleCheckRecord
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.processes import Process, ShellInput
from zeekagent.domain.resources import ContentBlock, SessionPatch
from zeekagent.domain.serialization import content_digest, new_id, utc_now


@pytest.fixture
async def recovery(pipeline):
    parent = pipeline.parent
    snapshot = await PipelineSnapshots(parent).capture()
    contract = AgentTaskContract(
        task="Check the fixed source.",
        acceptance_criteria=["Report real source or process evidence."],
        title="Fixed input check",
        purpose="verification",
    )
    binding = await prepare_binding(parent, contract)
    task = await pipeline.repository.create(
        "blocked-check",
        contract,
        parent.run.id,
        parent.run.generation,
        baseline_snapshot_id=snapshot["snapshot_id"],
        managed_by="verification",
        execution_binding=binding.model_dump(mode="json"),
    )
    invocation = await parent.journal.begin_invocation(
        task.run_id,
        task.generation,
        "blocked-check",
        kind="subagent",
        parent_id=parent.observer.invocation_id,
    )
    await parent.journal.finish_invocation(invocation.id, "cancelled")
    task = await pipeline.repository.change(
        task.id,
        task.revision,
        invocation_id=invocation.id,
        execution_epoch=1,
        status="blocked",
    )
    record = ModuleCheckRecord(
        scope_id="check",
        fingerprint="same-input",
        snapshot=snapshot,
        module_versions={"a": 1},
        status="blocked",
        task_id=task.id,
        run_id=task.run_id,
        attempts=1,
    )
    record.recovery_context_digest = await recovery_context(parent, task)
    return SimpleNamespace(parent=parent, task=task, record=record, repository=pipeline.repository)


async def record_blocker(recovery):
    parent, task = recovery.parent, recovery.task
    arguments = ShellInput(program=sys.executable, argv=["--version"]).model_dump(mode="json")
    blocker = unavailable(
        arguments,
        recovery.record.snapshot,
        "Test runtime unavailable.",
        environment_digest([sys.executable, "--version"]),
    )
    async with parent.journal.database.transaction() as transaction:
        await HistoryService(parent.journal.database).record_message(
            transaction,
            parent.run.session_id,
            "tool",
            [
                ContentBlock(
                    type="tool_result",
                    tool_name="run_validation",
                    text="Unavailable.",
                    data={"status": "error", **blocker.details},
                )
            ],
            turn_id=parent.run.turn_id,
            invocation_id=task.invocation_id,
        )
    recovery.record.recovery_context_digest = await recovery_context(parent, task)


async def cancel_for_shutdown(recovery, confirmed=True):
    recovery.task = await recovery.repository.change(
        recovery.task.id,
        recovery.task.revision,
        status="cancelled",
        result={"service_shutdown": confirmed},
    )


async def add_effect(recovery, *, status="succeeded", process_status=None, mismatched=False):
    parent, task, snapshot = recovery.parent, recovery.task, recovery.record.snapshot
    copy = await parent.copy()
    now, operation_id, process_id = utc_now(), new_id("operation"), new_id("process")
    argv = [sys.executable, "--version"]
    action = {
        "tool": "run_validation",
        "argv": argv,
        "execution_scope": "readonly_snapshot",
        "delegation_task_id": task.id,
        "delegation_epoch": task.execution_epoch,
        "before_snapshot_id": snapshot["snapshot_id"],
        "after_snapshot_id": snapshot["snapshot_id"],
        "snapshot_digest": "sha256:" + "0" * 64 if mismatched else snapshot["digest"],
        "verification_capture_config_digest": snapshot["capture_config_digest"],
        "environment_digest": environment_digest(argv),
    }
    context = ExecutionContext(mode="trusted_local", working_copy_id=copy.id)
    operation = Operation(
        id=operation_id,
        created_at=now,
        updated_at=now,
        run_id=task.run_id,
        job_id=None,
        invocation_id=task.invocation_id,
        generation=task.generation,
        normalized_action=action,
        action_digest=content_digest(action),
        target={},
        execution_context=context,
        status=status,
    )
    process = None
    if process_status:
        process = Process(
            id=process_id,
            created_at=now,
            updated_at=now,
            run_id=task.run_id,
            job_id=None,
            invocation_id=task.invocation_id,
            generation=task.generation,
            operation_id=operation.id,
            execution_context=context,
            command_digest=operation.action_digest,
            status=process_status,
            finished_at=now if process_status == "exited" else None,
            exit_code=0 if process_status == "exited" else None,
            termination_reason="completed" if process_status == "exited" else None,
        )
        operation.result = {
            "process_id": process.id,
            "exit_code": process.exit_code,
            "termination_reason": process.termination_reason or "unknown",
            "stdout_artifact_id": None,
            "stderr_artifact_id": None,
            "before_snapshot_id": snapshot["snapshot_id"],
            "after_snapshot_id": snapshot["snapshot_id"],
        }
    async with parent.journal.database.transaction() as transaction:
        await transaction.connection.execute(
            insert(operations).values(
                id=operation.id,
                version=1,
                owner_key="run:" + task.run_id,
                logical_key=operation.id,
                run_id=task.run_id,
                status=operation.status,
                snapshot_json=operation.model_dump(mode="json"),
            )
        )
        if process:
            await transaction.connection.execute(
                insert(processes).values(
                    id=process.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    run_id=task.run_id,
                    operation_id=operation.id,
                    status=process.status,
                    snapshot_json=process.model_dump(mode="json"),
                )
            )
    return process_id


async def test_unchanged_blocker_cannot_repeat_validation(recovery):
    await record_blocker(recovery)
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert not result.allowed
    assert "No changed" in result.reason


async def use_later_run(parent, runs):
    later = await accept(runs, parent.run.session_id, "recovery-continuation")
    async with runs.database.transaction() as transaction:
        parent.run = await save_run(transaction, later.model_copy(update={"generation": 99}))


async def test_fresh_run_or_generation_alone_does_not_unlock_recovery(recovery, execution):
    previous = recovery.record.recovery_context_digest
    await use_later_run(recovery.parent, execution[0])
    assert await recovery_context(recovery.parent, recovery.task) == previous
    assert not (await retryable_check(recovery.parent, recovery.record, recovery.task)).allowed


async def test_actual_live_permission_change_allows_bounded_retry(recovery):
    resources = ResourceService(recovery.parent.journal.database)
    session = await resources.get_session(recovery.parent.run.session_id)
    await resources.update_session(
        session.id, SessionPatch(permission_level="workspace_readonly"), session.version
    )
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert result.allowed
    assert result.context_digest != recovery.record.recovery_context_digest


async def test_runtime_change_in_old_invocation_blocker_allows_retry(
    recovery, execution, monkeypatch
):
    await record_blocker(recovery)
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_check_recovery.environment_digest",
        lambda argv: "changed-runtime",
    )
    await use_later_run(recovery.parent, execution[0])
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert result.allowed
    assert result.context_digest != recovery.record.recovery_context_digest


@pytest.mark.parametrize("status", ["running", "unknown"])
async def test_unknown_or_running_effects_block_recovery_even_after_handoff(recovery, status):
    await cancel_for_shutdown(recovery)
    await add_effect(recovery, status=status)
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert not result.allowed
    assert "effects" in result.reason


async def test_active_process_blocks_recovery_despite_completed_operation(recovery):
    await cancel_for_shutdown(recovery)
    await add_effect(recovery, process_status="running")
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert not result.allowed
    assert "processes" in result.reason


async def test_unreleased_worker_lease_blocks_even_cancelled_check(recovery):
    await cancel_for_shutdown(recovery)
    await TaskLeaseStore(recovery.parent.journal.database, "original-worker").acquire(
        recovery.task.id
    )
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert not result.allowed
    assert "lease" in result.reason


@pytest.mark.parametrize("reconciled_shutdown", [False, True])
async def test_cancelled_check_requires_reconciled_shutdown_or_changed_conditions(
    recovery, reconciled_shutdown
):
    await cancel_for_shutdown(recovery, reconciled_shutdown)
    assert (
        await retryable_check(recovery.parent, recovery.record, recovery.task)
    ).allowed == reconciled_shutdown


async def test_recovery_limit_is_not_reset_by_cancellation(recovery):
    await cancel_for_shutdown(recovery)
    recovery.record.attempts = MAX_CHECK_ATTEMPTS
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert not result.allowed
    assert "limit" in result.reason


@pytest.mark.parametrize("mismatched", [False, True])
async def test_only_exact_completed_readonly_receipts_are_offered_for_reuse(recovery, mismatched):
    await cancel_for_shutdown(recovery)
    process_id = await add_effect(recovery, process_status="exited", mismatched=mismatched)
    result = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert result.allowed
    assert result.settled_process_ids == (() if mismatched else (process_id,))


async def test_old_worker_snapshot_cannot_approve_recovery_after_task_advances(recovery):
    await cancel_for_shutdown(recovery)
    stale = recovery.task
    await recovery.repository.change(stale.id, stale.revision, status="queued")
    result = await retryable_check(recovery.parent, recovery.record, stale)
    assert not result.allowed
    assert "changed" in result.reason
