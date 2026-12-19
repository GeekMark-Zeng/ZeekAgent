"""Contract blockers must quote actual assigned requirements without changing task state."""

from types import SimpleNamespace

import pytest

from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    register_task_blocker,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.invocation_tools import (
    InvocationTools,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot


async def test_delivery_report_repair_exposes_reuse_guidance_without_accepting_it(repository):
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import task_view

    task = await repository.create(
        "report-only",
        AgentTaskContract(
            task="Implement a checked parser.",
            acceptance_criteria=["Reject invalid input."],
            title="Parser",
            purpose="implementation",
            writable_paths=["parser.py"],
        ),
        "run-current",
        1,
    )
    task = await repository.change(
        task.id,
        task.revision,
        status="blocked",
        result={
            "status": "blocked",
            "summary": "Ready delivery cannot rely on an unsuccessful test process.",
            "structured_result": {
                "status": "ready",
                "criteria": [
                    {
                        "criterion_id": "criterion-1",
                        "status": "passed",
                        "evidence": ["Observed output."],
                    }
                ],
                "process_ids": ["process-failed", "process-success"],
            },
        },
    )
    view = task_view(task)
    assert view["failure"]["recovery"] == "review_existing_receipts"
    assert "not require a fresh execution" in view["failure"]["next_step"]
    assert view["status"] == "blocked"
    assert "accept" not in view["allowed_actions"]


@pytest.mark.parametrize(
    "quotes",
    [
        ["Every cell must be solid."],
        ["Every cell must be solid.", "Every cell must be solid."],
        ["Every cell must be solid.", "A requirement that was never assigned."],
    ],
)
async def test_contract_conflict_cannot_use_missing_duplicate_or_invented_quotes(
    repository, quotes
):
    task = await repository.create(
        "contract",
        AgentTaskContract(
            task="Every cell must be solid. Some cells must be empty.",
            acceptance_criteria=["Use the clarified value."],
            title="Focused task",
            purpose="analysis",
        ),
        "run-1",
        1,
    )
    tools = SimpleNamespace(
        journal=SimpleNamespace(database=repository.database),
        configuration=SimpleNamespace(delegation_task_id=task.id),
        run=SimpleNamespace(development_id=task.development_id),
    )

    async def execute(**arguments):
        return await tools.catalog.handler("report_agent_blocked")(
            FileMutationCall("conflict"), arguments
        )

    tools.catalog = InvocationTools(ToolPermissionSnapshot(), lambda _: execute)
    register_task_blocker(tools)
    with pytest.raises(ServiceError, match="distinct, exact requirements"):
        await tools.catalog[-1].ainvoke(
            {
                "message": "Which condition applies?",
                "reason": "contract_conflict",
                "conflicting_requirements": quotes,
            }
        )
    assert await repository.get(task.id) == task
