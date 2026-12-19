"""Public task admission cannot duplicate pipeline-owned repair checks."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_agent_task_coordinator import repository as repository
from tests.runtime.test_agent_task_coordinator import verification_contract
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.verification.verification_context import (
    verification_repair_scope,
)


def admission(repository, *, harness=None):
    return SimpleNamespace(
        repository=repository,
        coordinator=SimpleNamespace(scheduling_enabled=True, start=AsyncMock()),
        parent=SimpleNamespace(
            run=SimpleNamespace(id="run-1"),
            files=None,
            configuration=SimpleNamespace(task_binding=None, harness=harness),
        ),
        delegation=SimpleNamespace(
            select=lambda reference: SimpleNamespace(
                agent=SimpleNamespace(definition=SimpleNamespace(name="tester"))
            )
        ),
    )


async def test_a_verification_role_does_not_authorize_user_dispatch_in_sim(repository):
    tools = admission(repository, harness=HarnessPolicy.select("sim", {}, {}, ()))
    with pytest.raises(ServiceError) as error:
        await AgentTaskTools.start(
            tools,
            FileMutationCall("unmanaged-review"),
            verification_contract("Inspect through a helper").model_dump(mode="json"),
        )
    assert error.value.details["reason"] == "sim_single_agent"
    assert await repository.list() == []
    tools.coordinator.start.assert_not_awaited()


async def test_start_rejects_new_repair_consultation_before_capture_or_dispatch(repository):
    tools = admission(repository)
    with verification_repair_scope([{"instructions": "Repeat the tests"}]):
        with pytest.raises(ServiceError) as error:
            await AgentTaskTools.start(
                tools,
                FileMutationCall("new-consultation"),
                verification_contract("Repeat the tests").model_dump(mode="json"),
            )
    assert error.value.details.get("reason") == "verification_followup_owned"
    assert await repository.list() == []
    tools.coordinator.start.assert_not_awaited()


async def test_replayed_existing_task_keeps_its_handle_inside_repair_scope(repository):
    contract = verification_contract("Previously admitted consultation")
    saved = await repository.create("existing", contract, "run-1", 1)
    tools = admission(repository)
    with verification_repair_scope([{"instructions": "Previously admitted consultation"}]):
        result = await AgentTaskTools.start(
            tools, FileMutationCall("existing"), contract.model_dump(mode="json")
        )
    assert result["task_id"] == saved.id
    assert await repository.list() == [saved]
    tools.coordinator.start.assert_not_awaited()
