"""Development delivery binds every criterion and receipt to one task execution."""

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import insert, update

from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import task_view
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_delivery import (
    validate_delivery,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import Process
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.domain.task_reports import DeliveryReport, validate_criteria


def delivery(**changes):
    return {
        "status": "ready",
        "summary": "Implemented the agreed behavior.",
        "criteria": [{"criterion_id": "criterion-1", "status": "passed", "evidence": ["logic.py"]}],
        "process_ids": [],
        "findings": [],
        "risks": [],
        **changes,
    }


def test_ready_delivery_cannot_hide_an_unmet_criterion():
    with pytest.raises(ValidationError):
        DeliveryReport.model_validate(
            delivery(
                criteria=[{"criterion_id": "criterion-1", "status": "blocked", "evidence": []}]
            )
        )


def test_delivery_requires_exact_assignment_criteria():
    report = DeliveryReport.model_validate(delivery())
    with pytest.raises(ValueError, match="every assigned criterion"):
        validate_criteria(report, ["Behavior", "Regression coverage"])
    assert validate_criteria(report, ["Behavior"]) is report


def test_delivery_rejects_duplicate_criteria_and_process_evidence():
    item = delivery()["criteria"][0]
    with pytest.raises(ValidationError):
        DeliveryReport.model_validate(delivery(criteria=[item, item]))
    with pytest.raises(ValidationError):
        DeliveryReport.model_validate(delivery(process_ids=["process-1", "process-1"]))


def test_failed_delivery_preserves_findings_and_unfinished_criteria():
    report = DeliveryReport.model_validate(
        delivery(
            status="failed",
            criteria=[{"criterion_id": "criterion-1", "status": "failed", "evidence": []}],
            findings=["The restart path fails after losing the final life."],
        )
    )
    assert report.findings == ["The restart path fails after losing the final life."]
    assert report.criteria[0].status == "failed"


async def save_process_evidence(repository, task):
    now = utc_now()
    action = {
        "tool": "run_validation",
        "delegation_task_id": task.id,
        "delegation_epoch": task.execution_epoch,
        "snapshot_digest": content_digest("tested snapshot"),
    }
    receipt = {
        "process_id": "process-local",
        "exit_code": 0,
        "termination_reason": "completed",
        "stdout_artifact_id": "artifact-stdout",
        "stderr_artifact_id": None,
    }
    operation = Operation(
        id="operation-local",
        created_at=now,
        updated_at=now,
        run_id=task.run_id,
        job_id=None,
        invocation_id=task.invocation_id,
        generation=task.generation,
        action_digest=content_digest(action),
        normalized_action=action,
        target={},
        execution_context={"mode": "isolated"},
        status="succeeded",
        result=receipt,
    )
    process = Process(
        id="process-local",
        created_at=now,
        updated_at=now,
        run_id=task.run_id,
        job_id=None,
        invocation_id=task.invocation_id,
        operation_id=operation.id,
        generation=task.generation,
        execution_context=operation.execution_context,
        command_digest=operation.action_digest,
        status="exited",
        started_at=now,
        finished_at=now,
        exit_code=0,
        termination_reason="completed",
        stdout_artifact_id="artifact-stdout",
    )
    async with repository.database.transaction() as transaction:
        await transaction.connection.execute(
            insert(operations).values(
                id=operation.id,
                version=1,
                owner_key=task.run_id,
                logical_key="local-check",
                run_id=task.run_id,
                status=operation.status,
                snapshot_json=operation.model_dump(mode="json"),
            )
        )
        await transaction.connection.execute(
            insert(processes).values(
                id=process.id,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
                run_id=task.run_id,
                operation_id=operation.id,
                status=process.status,
                snapshot_json=process.model_dump(mode="json"),
            )
        )
    return process, operation


@pytest.fixture
async def recorded_delivery(repository):
    task = await repository.create(
        "developer",
        AgentTaskContract(
            task="Implement logic.",
            acceptance_criteria=["Behavior is checked."],
            title="Focused task",
            purpose="analysis",
        ),
        "run-current",
        2,
    )
    task = await repository.change(
        task.id,
        task.revision,
        status="running",
        execution_epoch=3,
        invocation_id="invocation-current",
    )
    process, operation = await save_process_evidence(repository, task)
    result = {
        "status": "succeeded",
        "invocation_id": task.invocation_id,
        "structured_result": delivery(process_ids=[process.id]),
    }
    return task, process, operation, result


@pytest.mark.parametrize(
    "defect",
    [
        "process_run",
        "process_generation",
        "process_invocation",
        "operation_run",
        "operation_generation",
        "operation_invocation",
        "task_identity",
        "execution_epoch",
        "wrong_tool",
        "operation_failed",
        "other_invocation_pair",
        "missing_receipt",
        "receipt_exit_code",
        "receipt_termination",
        "receipt_output",
        "process_running",
        "process_failed",
        "process_unfinished",
        "process_cancelled",
        "unavailable_process",
    ],
)
async def test_delivery_blocks_unavailable_or_mismatched_process_evidence(
    repository, recorded_delivery, defect
):
    task, process, operation, result = recorded_delivery
    process_value = process.model_dump(mode="json")
    operation_value = operation.model_dump(mode="json")
    if defect.startswith("process_") and defect.split("_", 1)[1] in {
        "run",
        "generation",
        "invocation",
    }:
        field = defect.split("_", 1)[1]
        field = field if field == "generation" else field + "_id"
        process_value[field] = 99 if field == "generation" else "other-owner"
    elif defect.startswith("operation_") and defect.split("_", 1)[1] in {
        "run",
        "generation",
        "invocation",
    }:
        field = defect.split("_", 1)[1]
        field = field if field == "generation" else field + "_id"
        operation_value[field] = 99 if field == "generation" else "other-owner"
    elif defect == "task_identity":
        operation_value["normalized_action"]["delegation_task_id"] = "other-task"
    elif defect == "execution_epoch":
        operation_value["normalized_action"]["delegation_epoch"] -= 1
    elif defect == "wrong_tool":
        operation_value["normalized_action"]["tool"] = "run_shell"
    elif defect == "operation_failed":
        operation_value["status"] = "failed"
    elif defect == "other_invocation_pair":
        result["invocation_id"] = "invocation-other"
        process_value["invocation_id"] = "invocation-other"
        operation_value["invocation_id"] = "invocation-other"
    elif defect == "missing_receipt":
        operation_value["result"] = None
    elif defect == "receipt_exit_code":
        operation_value["result"]["exit_code"] = 1
    elif defect == "receipt_termination":
        operation_value["result"]["termination_reason"] = "timeout"
    elif defect == "receipt_output":
        operation_value["result"]["stdout_artifact_id"] = "other-output"
    elif defect == "process_running":
        process_value["status"] = "running"
    elif defect == "process_failed":
        process_value["exit_code"] = 1
    elif defect == "process_unfinished":
        process_value["finished_at"] = None
    elif defect == "process_cancelled":
        process_value["termination_reason"] = "cancelled"
    elif defect == "unavailable_process":
        result["structured_result"]["process_ids"] = ["process-missing"]
    async with repository.database.transaction() as transaction:
        await transaction.connection.execute(
            update(processes)
            .where(processes.c.id == process.id)
            .values(snapshot_json=process_value)
        )
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation.id)
            .values(snapshot_json=operation_value)
        )
    checked = await validate_delivery(repository.database, task, result)
    assert checked["status"] == "blocked", checked
    assert checked["structured_result"] == result["structured_result"]
    assert "delivery" not in checked


async def test_ready_delivery_retains_exact_receipts_but_does_not_accept_or_mutate_task(
    repository, recorded_delivery
):
    task, process, operation, result = recorded_delivery
    checked = await validate_delivery(repository.database, task, result)
    assert checked["status"] == "succeeded"
    assert checked["delivery"]["process_evidence"] == [
        {
            "process_id": process.id,
            "snapshot_digest": operation.normalized_action["snapshot_digest"],
            "exit_code": 0,
            "stdout_artifact_id": process.stdout_artifact_id,
            "stderr_artifact_id": None,
        }
    ]
    assert await repository.get(task.id) == task


@pytest.mark.parametrize(
    "changed",
    [
        {"execution_epoch": 4},
        {"invocation_id": "invocation-replacement"},
        {"run_id": "run-replacement"},
        {"generation": 3},
    ],
)
async def test_late_delivery_cannot_validate_after_the_persisted_task_execution_was_replaced(
    repository, recorded_delivery, changed
):
    task, _, _, result = recorded_delivery
    current = await repository.change(task.id, task.revision, **changed)
    checked = await validate_delivery(repository.database, current, result)
    assert checked["status"] == "blocked"
    assert "delivery" not in checked


@pytest.mark.parametrize(
    "defect",
    [None, "missing_invocation", "other_invocation", "missing_criterion", "extra_criterion"],
)
async def test_delivery_without_processes_still_validates_assignment_without_process_reads(
    recorded_delivery, defect
):
    task, _, _, _ = recorded_delivery
    result = {
        "status": "succeeded",
        "invocation_id": task.invocation_id,
        "structured_result": delivery(),
    }
    if defect == "missing_invocation":
        result.pop("invocation_id")
    elif defect == "other_invocation":
        result["invocation_id"] = "invocation-other"
    elif defect == "missing_criterion":
        result["structured_result"]["criteria"] = []
    elif defect == "extra_criterion":
        result["structured_result"]["criteria"].append(
            {"criterion_id": "criterion-2", "status": "passed", "evidence": ["extra"]}
        )
    # No engine is supplied: evidence-free delivery must not open a process query.
    checked = await validate_delivery(SimpleNamespace(), task, result)
    assert checked["status"] == ("blocked" if defect else "succeeded")
    assert ("delivery" in checked) is (defect is None)


async def test_compact_task_view_keeps_full_delivery_accessible_by_explicit_detail(
    recorded_delivery,
):
    task, _, _, result = recorded_delivery
    task = task.model_copy(
        update={
            "result": {**result, "summary": "Verified implementation. " * 80},
            "contract": task.contract.model_copy(update={"task": "Implementation scope. " * 80}),
        }
    )
    compact = task_view(task)
    assert len(compact["task"]) == 256 and len(compact["summary"]) == 512
    assert compact["has_result"] is True and "result" not in compact
    complete = task_view(task, details=True)
    assert complete["task"] == task.contract.task
    assert complete["result"] == task.result
    assert complete["acceptance_criteria"] == task.contract.acceptance_criteria


async def test_ready_delivery_only_unlocks_dependent_tasks_after_coordinator_acceptance(repository):
    downstream_started = asyncio.Event()

    async def execute(task):
        if task.contract.task == "Integrate":
            downstream_started.set()
            return {"status": "succeeded", "summary": "Dependency was accepted."}
        current = await repository.change(
            task.id, task.revision, invocation_id="invocation-developer"
        )
        process, _ = await save_process_evidence(repository, current)
        return await validate_delivery(
            repository.database,
            current,
            {
                "status": "succeeded",
                "invocation_id": current.invocation_id,
                "structured_result": delivery(process_ids=[process.id]),
            },
        )

    coordinator = AgentTaskCoordinator(repository, execute, run_id="run-current", generation=1)
    try:
        implementation = await coordinator.start(
            "implement",
            AgentTaskContract(
                task="Implement",
                acceptance_criteria=["Behavior is checked."],
                title="Focused task",
                purpose="analysis",
            ),
        )
        await asyncio.wait_for(coordinator.workers[implementation.id], 2)
        implemented = await repository.get(implementation.id)
        assert implemented.status == "succeeded"
        dependent = await coordinator.start(
            "integrate",
            AgentTaskContract(
                task="Integrate",
                acceptance_criteria=["Complete the integration."],
                depends_on=[implementation.id],
                title="Focused task",
                purpose="analysis",
            ),
        )
        assert (await repository.get(dependent.id)).status == "queued"
        assert not downstream_started.is_set()
        assert implemented.id in {task.id for task in await coordinator.pending()}
        accepted = await coordinator.reply(
            implemented.id, implemented.revision, "accept", "Reviewed the delivery evidence."
        )
        assert accepted.status == "accepted"
        await asyncio.wait_for(coordinator.workers[dependent.id], 2)
        assert downstream_started.is_set()
    finally:
        await coordinator.close(cancelled=False)
