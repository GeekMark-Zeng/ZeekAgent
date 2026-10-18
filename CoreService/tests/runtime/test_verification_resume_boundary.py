"""A verification replay must reach its saved inner wait without restarting pipeline workers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from tests.runtime.test_agent_task_coordinator import contract, verification_contract
from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.application.file_mutations import FileMutationCall
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.verification import VerificationSettings
from zeekagent.runtime.agent_task_coordinator import AgentTaskCoordinator
from zeekagent.runtime.agent_task_tools import AgentTaskTools, task_view
from zeekagent.runtime.verification_graph import VerificationState
from zeekagent.runtime.verification_stage import VerificationStage


async def test_nested_recovery_resumes_while_another_pipeline_check_is_running(repository):
    coordinator = AgentTaskCoordinator(repository, AsyncMock(), run_id="run-1", generation=1)
    effects = []

    async def saved_work(state):
        effects.append("completed repair")
        worker = await repository.create(
            "pipeline-check",
            verification_contract("review"),
            "run-1",
            1,
            managed_by="verification",
        )
        await repository.change(worker.id, worker.revision, status="running")
        return {}

    async def wait_for_event(state):
        event = interrupt({"kind": "agent_tasks_wait", "after_cursor": 0})
        return {"messages": [event]}

    inner = StateGraph(VerificationState)
    inner.add_node("saved_work", saved_work)
    inner.add_node("wait_for_event", wait_for_event)
    inner.add_edge(START, "saved_work")
    inner.add_edge("saved_work", "wait_for_event")
    inner.add_edge("wait_for_event", END)
    repair_graph = inner.compile()

    async def repair(state):
        result = await repair_graph.ainvoke(state)
        if result.get("__interrupt__"):
            raise GraphInterrupt(tuple(result["__interrupt__"]))
        return result["messages"]

    parent = SimpleNamespace(
        configuration=SimpleNamespace(handoff_context={}, collaboration_mode="ultrabuild")
    )
    stage = VerificationStage(
        SimpleNamespace(parent=parent, tasks=SimpleNamespace(barrier=coordinator.barrier)),
        VerificationSettings(),
        repair,
    )
    stage.publish = AsyncMock()

    async def verify(state):
        return {"messages": await stage.recover(state)}

    outer = StateGraph(VerificationState)
    outer.add_node("verify", verify)
    outer.add_edge(START, "verify")
    outer.add_edge("verify", END)
    graph = outer.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "verification-wakeup"}}
    paused = await graph.ainvoke({"messages": [], "reports": {}}, config)
    assert paused["__interrupt__"] and effects == ["completed repair"]
    completed = await graph.ainvoke(
        Command(resume={paused["__interrupt__"][0].id: "A sibling check finished."}), config
    )
    assert completed["messages"] == ["A sibling check finished."]
    assert effects == ["completed repair"]
    (worker,) = await repository.list()
    assert worker.status == "running"


@pytest.mark.parametrize("action", ["accept", "resume", "takeover"])
async def test_public_reply_cannot_mutate_a_pipeline_owned_check(repository, action):
    worker = await repository.create(
        "service-check",
        verification_contract("review"),
        "run-1",
        1,
        managed_by="verification",
    )
    worker = await repository.change(worker.id, worker.revision, status="succeeded")
    coordinator = SimpleNamespace(scheduling_enabled=True, reply=AsyncMock(return_value=worker))
    tools = SimpleNamespace(repository=repository, coordinator=coordinator)
    with pytest.raises(ServiceError) as error:
        await AgentTaskTools.reply(
            tools,
            FileMutationCall("reply"),
            {
                "task_id": worker.id,
                "expected_revision": worker.revision,
                "action": action,
            },
        )
    assert error.value.details["reason"] == "verification_pipeline_owned"
    assert "fresh snapshot" in error.value.message
    assert (await repository.get(worker.id)) == worker
    coordinator.reply.assert_not_awaited()
    assert not {"accept", "resume", "takeover"} & set(task_view(worker)["allowed_actions"])


async def test_implementation_barrier_keeps_assignment_acceptance_and_unknown_effect_guards(
    repository,
):
    check = await repository.create(
        "check", verification_contract("review"), "run-1", 1, managed_by="verification"
    )
    check = await repository.change(check.id, check.revision, status="running")
    coordinator = AgentTaskCoordinator(repository, AsyncMock(), run_id="run-1", generation=1)
    await coordinator.barrier(include_verification=False)
    with pytest.raises(ServiceError):
        await coordinator.barrier()
    task = await repository.create("developer", contract("module"), "run-1", 1)
    with pytest.raises(ServiceError) as error:
        await coordinator.barrier(include_verification=False)
    assert error.value.details["task_ids"] == [task.id]
    await repository.change(task.id, task.revision, status="accepted")
    await repository.change(check.id, check.revision, status="unknown")
    with pytest.raises(ServiceError) as error:
        await coordinator.barrier(include_verification=False)
    assert error.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
