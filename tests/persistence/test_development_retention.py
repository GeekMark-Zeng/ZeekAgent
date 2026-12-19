"""Completed development histories follow retention while recovery remains available."""

from langgraph.checkpoint.base import empty_checkpoint

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_retention import pin_task_checkpoint
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    finish_development,
)
from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.service.internal.application.checkpoint_retention import CheckpointRetention


async def test_child_retention_protects_active_development_and_pinned_completed_history(execution):
    runs, driver, session, *_ = execution
    run = await accept(
        runs,
        session,
    )
    await runs.claim("retention-fixture")
    admitted = await runs.configuration(run.id)
    repository = AgentTaskRepository(runs.database, admitted.development_id)
    task = await repository.create(
        "child",
        AgentTaskContract(
            task="Implement controls",
            acceptance_criteria=["Keys move the player"],
            title="Focused task",
            purpose="analysis",
        ),
        run.id,
        run.generation,
    )
    task = await repository.change(task.id, task.revision, status="accepted")
    thread = "agent-task:" + task.id
    saver = driver.connections.saver
    saved = []
    for step in range(5):
        point = empty_checkpoint()
        config = (
            saved[-1] if saved else {"configurable": {"thread_id": thread, "checkpoint_ns": ""}}
        )
        saved.append(
            await saver.aput(config, point, {"source": "loop", "step": step, "parents": {}}, {})
        )
    service = CheckpointRetention(runs.database, saver, 2)
    assert (await service.prune()).removed == 0
    assert await saver.aget_tuple(saved[0]) is not None
    async with runs.database.transaction() as transaction:
        await pin_task_checkpoint(
            transaction.connection,
            admitted.development_id,
            "handoff",
            thread,
            "",
            saved[0]["configurable"]["checkpoint_id"],
        )
        await finish_development(
            transaction.connection, admitted.development_id, run.id, succeeded=True
        )
    await runs.finish(run.id, run.generation, "succeeded")
    result = await service.prune()
    assert result.removed == 2
    assert await saver.aget_tuple(saved[0]) is not None
    assert await saver.aget_tuple(saved[1]) is None
    assert await saver.aget_tuple(saved[-1]) is not None
