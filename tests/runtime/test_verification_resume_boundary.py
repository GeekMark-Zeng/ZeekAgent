"""A verification replay must reach its saved inner wait without restarting pipeline workers."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from tests.runtime.test_agent_task_coordinator import contract, verification_contract
from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_coordinator import (
    AgentTaskCoordinator,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_tools import (
    AgentTaskTools,
    task_view,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard import (
    resume_scope_tasks,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.engines.langgraph.verification.verification_graph import VerificationState
from zeekagent.adapters.engines.langgraph.verification.verification_stage import VerificationStage
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.verification import VerificationSettings


@pytest.mark.parametrize("same_run", [False, True])
async def test_scope_updates_do_not_restart_a_previous_runs_pipeline_check(
    repository, tmp_path, monkeypatch, same_run
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy as file_policy
    import zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard as scope_guard

    task = await repository.create(
        "old-check", verification_contract("review"), "run-1", 1, managed_by="verification"
    )
    task = await repository.change(
        task.id,
        task.revision,
        status="blocked",
        result={"constraint_suspended": True, "constraint_blocker": {"revision": 1}},
    )
    reply = AsyncMock()
    tools = SimpleNamespace(
        repository=repository,
        coordinator=SimpleNamespace(scheduling_enabled=True, reply=reply),
        parent=SimpleNamespace(
            files=SimpleNamespace(root=tmp_path),
            file_lock=asyncio.Lock(),
            run=SimpleNamespace(id="run-1" if same_run else "run-2"),
        ),
    )
    monkeypatch.setattr(
        scope_guard,
        "current_scope",
        AsyncMock(return_value=SimpleNamespace(pending=False, revision=2, steering_tasks={})),
    )
    monkeypatch.setattr(file_policy, "task_baseline", AsyncMock(return_value="snapshot-current"))

    await resume_scope_tasks(tools)

    if same_run:
        assert reply.await_count == 1
        assert reply.await_args.args[:3] == (task.id, task.revision, "resume")
        assert reply.await_args.kwargs == {"baseline_snapshot_id": "snapshot-current"}
    else:
        reply.assert_not_awaited()
    assert (await repository.get(task.id)) == task


async def test_scoped_verification_feedback_preserves_the_actual_blocker(repository):
    blocker = {
        "kind": "task_constraint",
        "path": "src/locked.py",
        "effect": "write",
        "message": "The file operation is outside the current task scope.",
    }
    executor = TaskExecutor(
        SimpleNamespace(),
        SimpleNamespace(
            configuration=SimpleNamespace(limits={}),
            run=SimpleNamespace(id="run-1", generation=1),
        ),
        ModelCallScope(),
    )
    executor.tasks = SimpleNamespace(
        repository=repository,
        start=AsyncMock(return_value={"task_id": "blocked-check"}),
        wait_result=AsyncMock(
            return_value={
                "task_id": "blocked-check",
                "task_revision": 3,
                "task_status": "blocked",
                "invocation_id": "invocation-check",
                "constraint_suspended": True,
                "constraint_blocker": blocker,
            }
        ),
    )

    with pytest.raises(ServiceError) as error:
        await executor.execute_report(
            FileMutationCall("verify:scope-feedback"), {"task": "Inspect the changes."}
        )

    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert blocker["message"] in error.value.message
    assert error.value.details["invocation_id"] == "invocation-check"
    assert error.value.details["task_id"] == "blocked-check"
    assert error.value.details["task_revision"] == 3
    assert error.value.details["constraint_blocker"] == blocker
    executor.tasks.start.assert_awaited_once()
    executor.tasks.wait_result.assert_awaited_once_with("blocked-check")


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

    parent = SimpleNamespace(configuration=SimpleNamespace(task_scope_required=True))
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
    coordinator = AgentTaskCoordinator(repository, AsyncMock(), run_id="run-1", generation=1)
    coordinator.reply = AsyncMock(return_value=worker)
    tools = object.__new__(AgentTaskTools)
    tools.repository = repository
    tools.coordinator = coordinator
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
