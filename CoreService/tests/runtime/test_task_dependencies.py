"""Dependency context is accepted, attributed and bounded independently of history size."""

import pytest

from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract
from zeekagent.modules.agent.internal.runtime.task_dependencies import (
    DEPENDENCY_CONTEXT_BYTES,
    accepted_dependency_context,
)


def task(identifier, **changes):
    return AgentTask(
        id=identifier,
        development_id="development",
        run_id="run",
        generation=1,
        logical_key=identifier,
        contract=AgentTaskContract(
            task="Implement the assigned part",
            acceptance_criteria=["Return evidence"],
            title="Focused task",
            purpose="analysis",
        ),
        status="accepted",
        revision=7,
        baseline_snapshot_id="snapshot-current",
        result={"summary": "Implemented input interface", "artifact_ids": ["receipt"]},
    ).model_copy(update=changes)


def test_dependency_context_retains_identity_version_and_receipts_without_unrelated_history():
    value = task("upstream")
    value.result["full_history"] = "UNRELATED_PRIVATE_HISTORY"
    result = accepted_dependency_context([value])
    assert '"task_id":"upstream"' in result
    assert '"revision":7' in result
    assert "snapshot-current" in result and "receipt" in result
    assert "Implemented input interface" in result
    assert "UNRELATED_PRIVATE_HISTORY" not in result


def test_dependency_context_budget_preserves_ids_for_omitted_reports():
    tasks = [
        task(f"upstream-{index:02d}", result={"summary": "long evidence " * 4000})
        for index in range(64)
    ]
    result = accepted_dependency_context(tasks)
    assert len(result.encode("utf-8")) <= DEPENDENCY_CONTEXT_BYTES
    assert all(task.id in result for task in tasks)
    assert '"omitted_task_ids":[' in result
    assert "..." in result


def test_unaccepted_dependencies_cannot_be_presented_as_accepted_evidence():
    with pytest.raises(ValueError, match="Only accepted"):
        accepted_dependency_context([task("unfinished", status="succeeded")])
