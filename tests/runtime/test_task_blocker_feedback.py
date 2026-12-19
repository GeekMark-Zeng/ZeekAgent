"""Reject empty coordination stubs and retain actionable blockers for parent recovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    TaskBlockedInput,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_failures import TaskModelFailure
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)


@pytest.mark.parametrize("message", ["placeholder", " TODO ", "tbd", "..."])
def test_coordination_blockers_require_a_real_message_instead_of_a_stub(message):
    with pytest.raises(ValidationError, match="concrete"):
        TaskBlockedInput.model_validate({"message": message})


def test_coordination_blockers_preserve_a_concrete_missing_fact():
    value = TaskBlockedInput.model_validate(
        {"message": "Which input schema version does the parser accept?"}
    )
    assert value.message == "Which input schema version does the parser accept?"


async def test_verification_coordination_blocker_returns_its_identity_and_reason_to_parent(
    execution,
):
    runs, driver, session_id, *_ = execution
    run = await accept(runs, session_id)
    parent = SimpleNamespace(configuration=await runs.configuration(run.id), run=run)
    executor = TaskExecutor(driver, parent, ModelCallScope())
    blocked = {
        "status": "blocked",
        "task_status": "blocked",
        "task_id": "review-task",
        "task_revision": 3,
        "invocation_id": "review-invocation",
        "questions": [
            {
                "kind": "agent_task_blocked",
                "message": "The documented return contract conflicts with the requested invariant.",
            }
        ],
    }
    executor.tasks = SimpleNamespace(
        repository=SimpleNamespace(list=AsyncMock(return_value=[])),
        start=AsyncMock(return_value={"task_id": "review-task"}),
        wait_result=AsyncMock(return_value=blocked),
    )
    with pytest.raises(TaskModelFailure) as failure:
        await executor.execute_report(
            FileMutationCall(logical_key="verify:review"), {"task": "Review the queue."}
        )
    assert failure.value.diagnostic.code == "verification_task_blocked"
    assert "documented return contract" in failure.value.diagnostic.message
    assert failure.value.result == blocked
    assert failure.value.invocation_id == "review-invocation"
    executor.tasks.start.assert_awaited_once()
    executor.tasks.wait_result.assert_awaited_once_with("review-task")


async def test_rejected_success_evidence_returns_receipts_for_bounded_parent_recovery(
    execution, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.verification_stage as module
    from tests.runtime.test_verification_graph import report
    from zeekagent.domain.verification import (
        VerificationCheck,
        VerificationReport,
        VerificationSettings,
    )

    runs, driver, session_id, *_ = execution
    run = await accept(runs, session_id)
    parent = SimpleNamespace(
        run=run,
        configuration=(await runs.configuration(run.id)).model_copy(
            update={"task_scope_required": False}
        ),
        observer=SimpleNamespace(parent_attempt_id="parent-attempt"),
        journal=driver.journal,
        mutations=None,
    )
    claimed = VerificationReport.model_validate({**report(), "process_ids": ["failed-harness"]})
    receipts = [{"process_id": "failed-harness", "exit_code": 1, "status": "exited"}]
    rejected = claimed.model_copy(
        update={"status": "blocked", "summary": "Success cites an unsuccessful process."}
    )
    for name, value in {
        "review_context": "{}",
        "verification_read_paths": ([], []),
        "retained_verification_reports": [],
        "validate_receipts": (rejected, receipts),
        "observed_dependencies": (True, ["app.py"]),
        "current_blocked_commands": [],
        "reusable_processes": {},
    }.items():
        monkeypatch.setattr(module, name, AsyncMock(return_value=value))
    delegation = SimpleNamespace(
        parent=parent,
        tasks=None,
        execute_report=AsyncMock(
            return_value={
                "task_id": "check-task",
                "invocation_id": "check-invocation",
                "structured_result": claimed.model_dump(mode="json"),
            }
        ),
    )
    repair = AsyncMock()
    stage = module.VerificationStage(delegation, VerificationSettings(), repair)
    stage.receipt_inputs = AsyncMock(return_value={})
    stage.snapshots.dependency_digest = AsyncMock(return_value="same-source")
    snapshot = {
        "snapshot_id": "fixed",
        "digest": "same-source",
        "capture_config_digest": "same-env",
    }
    result = await stage.check(
        VerificationCheck(name="acceptance", stage="review", instructions="Check the entry."),
        {
            "snapshot": snapshot,
            "baseline": snapshot,
            "original_paths": [],
            "changed_paths": [],
            "reports": {},
        },
    )
    assert result["report"]["status"] == "blocked"
    assert result["receipts"] == receipts
    assert result["failure"]["error"]["code"] == "verification_evidence_invalid"
    assert result["failure"]["task_id"] == "check-task"
    assert result["failure"]["structured_result"] == claimed.model_dump(mode="json")
    assert result["failure"]["error"]["details"]["receipts"] == receipts
    delegation.execute_report.assert_awaited_once()
    repair.assert_not_awaited()
