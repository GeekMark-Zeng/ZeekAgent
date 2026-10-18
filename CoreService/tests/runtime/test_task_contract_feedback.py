"""Contract blockers must quote actual assigned requirements without changing task state."""

from types import SimpleNamespace

import pytest

from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ServiceError
from zeekagent.runtime.agent_task_tools import register_task_blocker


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
        external={},
        tools=[],
        journal=SimpleNamespace(database=repository.database),
        configuration=SimpleNamespace(delegation_task_id=task.id),
        run=SimpleNamespace(development_id=task.development_id),
    )

    async def execute(**arguments):
        return await tools.external["report_agent_blocked"](FileMutationCall("conflict"), arguments)

    tools.executor = lambda name: execute
    register_task_blocker(tools)
    with pytest.raises(ServiceError, match="distinct, exact requirements"):
        await tools.tools[-1].ainvoke(
            {
                "message": "Which condition applies?",
                "reason": "contract_conflict",
                "conflicting_requirements": quotes,
            }
        )
    assert await repository.get(task.id) == task
