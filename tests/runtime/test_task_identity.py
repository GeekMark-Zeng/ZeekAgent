"""Generic tasks cannot use a missing, altered or differently rooted execution identity."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_bindings import prepare_binding
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.agents import AgentPatch
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.task_execution import TaskExecutionBinding


@pytest.fixture
async def assignment(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    run = await accept(runs, session)
    await runs.claim("identity")
    configuration = await runs.configuration(run.id)
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "identity-parent")
    observer = ModelObserver(driver.journal, invocation.id)
    parent = FileToolMiddleware(
        run,
        configuration,
        driver.settings,
        observer,
        GraphEventProjection(observer),
        driver.processes,
        driver.credentials,
    )
    await parent.prepare()
    executor = TaskExecutor(driver, parent, ModelCallScope())
    await executor.register()
    tasks = executor.tasks
    tasks.coordinator.scheduling_enabled = tasks.coordinator.allow_verification = False
    contract = AgentTaskContract(
        title="developer",
        purpose="analysis",
        task="Inspect supplied input.",
        acceptance_criteria=["Return supported findings."],
    )
    binding = await prepare_binding(parent, contract)
    task = await tasks.repository.create(
        "identity",
        contract,
        run.id,
        run.generation,
        execution_binding=binding.model_dump(mode="json"),
    )
    task = await tasks.repository.change(
        task.id, task.revision, status="running", execution_epoch=1
    )
    binding = TaskExecutionBinding.model_validate(task.execution_binding)
    child = executor.child_configuration(binding, []).model_copy(
        update={
            "delegation_task_id": task.id,
            "delegation_epoch": task.execution_epoch,
        }
    )
    return runs, driver, child


async def test_task_authority_cannot_be_applied_to_a_different_workspace(assignment):
    runs, driver, child = assignment
    assert child.workspace_id is not None
    stale = child.model_copy(update={"workspace_id": "unrelated-workspace"})
    with pytest.raises(ServiceError) as denied:
        await AgentPolicy(runs.database, driver.settings, stale).current_limit("read_file")
    assert denied.value.status_code == 403


@pytest.mark.parametrize("defect", ["missing", "tampered", "ancestor", "epoch", "parent_disabled"])
async def test_frozen_identity_and_live_source_reductions_are_enforced(assignment, defect):
    runs, driver, child = assignment
    policy = AgentPolicy(runs.database, driver.settings, child)
    allowed = await policy.current_limit("read_file")
    assert allowed.permission == "workspace_readonly"
    assert "write_file" not in allowed.allowed_tools
    if defect == "missing":
        child.task_binding = None
    elif defect == "tampered":
        child.task_binding = {**child.task_binding, "permission": "full"}
    elif defect == "ancestor":
        child.ancestor_agent_bindings = [child.parent_agent_binding]
    elif defect == "epoch":
        child.delegation_epoch += 1
    else:
        service = AgentService(runs.database, driver.settings)
        parent = await service.get(child.parent_agent_binding.id)
        await service.change(parent.id, AgentPatch(enabled=False), parent.version)
    with pytest.raises(ServiceError) as caught:
        await policy.current_limit("read_file")
    assert caught.value.status_code == 403
