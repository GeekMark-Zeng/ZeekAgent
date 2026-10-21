"""Reject empty coordination stubs and retain actionable blockers for parent recovery."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.runtime.agent_task_tools import TaskBlockedInput
from zeekagent.runtime.model_scope import ModelCallScope
from zeekagent.runtime.task_executor import TaskExecutor
from zeekagent.runtime.task_failures import TaskModelFailure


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
