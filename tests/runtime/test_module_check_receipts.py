"""Recovered readonly receipts keep their original identity and are revalidated at use."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_check_recovery import add_effect, cancel_for_shutdown
from tests.runtime.test_module_check_recovery import recovery as recovery
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_check_recovery import (
    retryable_check,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_checks import collect_check
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import prepare_binding
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.module_pipeline import ModuleVerificationScope
from zeekagent.domain.verification import VerificationReport


@pytest.fixture
async def retained_check(recovery):
    process_id = await add_effect(recovery, process_status="exited")
    await cancel_for_shutdown(recovery)
    decision = await retryable_check(recovery.parent, recovery.record, recovery.task)
    assert decision.allowed and decision.settled_process_ids == (process_id,)
    contract = AgentTaskContract(
        task="Review the preserved command evidence.",
        acceptance_criteria=["Return supported conclusions."],
        title="Retained evidence check",
        purpose="verification",
    )
    binding = await prepare_binding(recovery.parent, contract)
    replacement = await recovery.repository.create(
        "replacement-check",
        contract,
        recovery.task.run_id,
        recovery.task.generation,
        baseline_snapshot_id=recovery.record.snapshot["snapshot_id"],
        managed_by="verification",
        execution_binding=binding.model_dump(mode="json"),
    )
    invocation = await recovery.parent.journal.begin_invocation(
        replacement.run_id,
        replacement.generation,
        "replacement-check",
        kind="subagent",
        parent_id=recovery.parent.observer.invocation_id,
    )
    await recovery.parent.journal.finish_invocation(invocation.id, "succeeded")
    report = VerificationReport(
        status="passed",
        summary="The saved command verifies the required behavior.",
        findings=[],
        affected_paths=[],
        dependency_paths=[],
        process_ids=[process_id],
    )
    replacement = await recovery.repository.change(
        replacement.id,
        replacement.revision,
        status="succeeded",
        invocation_id=invocation.id,
        execution_epoch=1,
        result={"structured_result": report.model_dump(mode="json")},
    )
    record = recovery.record.model_copy(
        update={"task_id": replacement.id, "status": "queued", "retained_process_ids": [process_id]}
    )
    scope = ModuleVerificationScope.model_validate(
        {
            "id": "check",
            "level": "module",
            "module_ids": ["a"],
            "check": {
                "name": "test",
                "stage": "test",
                "requires_process": True,
                "instructions": "Verify the fixed input using real evidence.",
            },
        }
    )
    return SimpleNamespace(
        source=recovery, task=replacement, record=record, scope=scope, process_id=process_id
    )


async def collect(case):
    return await collect_check(case.source.parent, case.scope, case.record, case.task)


async def test_settled_cancelled_worker_receipt_can_support_the_new_report(retained_check):
    report, receipts = await collect(retained_check)
    assert report.status == "passed"
    assert report.process_ids == [retained_check.process_id]
    assert [receipt["process_id"] for receipt in receipts] == [retained_check.process_id]
    assert (
        await retained_check.source.repository.get(retained_check.source.task.id)
    ).status == "cancelled"


async def test_unapproved_old_receipt_cannot_be_imported_by_the_new_verifier(retained_check):
    retained_check.record.retained_process_ids = []
    report, receipts = await collect(retained_check)
    assert report.status == "blocked"
    assert not receipts


async def test_new_worker_and_retained_receipts_are_validated_under_separate_identities(
    retained_check,
):
    case = retained_check
    current = SimpleNamespace(parent=case.source.parent, task=case.task, record=case.record)
    additional = await add_effect(current, process_status="exited")
    result = case.task.result["structured_result"]
    result["process_ids"].append(additional)
    case.task = await case.source.repository.change(
        case.task.id, case.task.revision, result={"structured_result": result}
    )

    report, receipts = await collect(case)

    assert report.status == "passed"
    assert {receipt["process_id"] for receipt in receipts} == {case.process_id, additional}


@pytest.mark.parametrize("change", ["environment", "snapshot", "capture", "generation", "owner"])
async def test_retained_receipt_is_rechecked_when_its_evidence_changes(retained_check, change):
    case = retained_check
    async with case.source.parent.journal.database.transaction() as transaction:
        operation_id = await transaction.connection.scalar(
            select(processes.c.operation_id).where(processes.c.id == case.process_id)
        )
        value = await transaction.connection.scalar(
            select(operations.c.snapshot_json).where(operations.c.id == operation_id)
        )
        if change == "generation":
            value["generation"] += 1
        elif change == "owner":
            value["normalized_action"]["delegation_task_id"] = {"invalid": "owner"}
        else:
            field = {
                "environment": "environment_digest",
                "snapshot": "snapshot_digest",
                "capture": "verification_capture_config_digest",
            }[change]
            value["normalized_action"][field] = "sha256:" + "0" * 64
        await transaction.connection.execute(
            update(operations).where(operations.c.id == operation_id).values(snapshot_json=value)
        )

    report, receipts = await collect(case)

    assert report.status == "blocked"
    assert not receipts


@pytest.mark.parametrize("activity", ["unknown_operation", "running_process", "worker_lease"])
async def test_old_worker_must_remain_settled_at_receipt_consumption(retained_check, activity):
    case = retained_check
    if activity == "worker_lease":
        lease = await TaskLeaseStore(
            case.source.parent.journal.database, "unexpected-worker"
        ).acquire(case.source.task.id)
        assert lease is not None
    elif activity == "unknown_operation":
        await add_effect(case.source, status="unknown")
    else:
        await add_effect(case.source, status="running", process_status="running")

    report, receipts = await collect(case)

    assert report.status == "blocked"
    assert not receipts
