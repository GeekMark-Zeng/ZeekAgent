"""Direct scheduler changes to the current owner and promptly drain new work."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_task_mailbox import assignment
from tests.runtime.test_task_mailbox import repository as repository
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler import (
    AgentTaskScheduler,
)
from zeekagent.adapters.engines.langgraph.verification.verification_evidence import (
    accepted_child_invocations,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.agent_tasks import AgentTaskContract


async def test_accepted_child_evidence_belongs_to_the_run_that_executed_the_resume(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    original = await runs.claim("first")
    tasks = AgentTaskRepository(runs.database, original.development_id)
    task = await tasks.create(
        "review",
        AgentTaskContract(
            task="Review the migration.",
            title="Migration",
            purpose="analysis",
            acceptance_criteria=["Review the current migration."],
        ),
        original.id,
        original.generation,
    )
    task = await tasks.change(task.id, task.revision, status="blocked")
    await runs.finish(original.id, original.generation, "failed", "Need more information.")
    await accept(runs, session, key="resume")
    resumed = await runs.claim("second")
    assert resumed.development_id == original.development_id
    main = await driver.journal.begin_invocation(resumed.id, resumed.generation, "main")
    child = await driver.journal.begin_invocation(
        resumed.id,
        resumed.generation,
        "review",
        kind="subagent",
        parent_id=main.id,
        task_id=task.id,
    )
    await driver.journal.finish_invocation(child.id, "succeeded")
    task = await tasks.change(
        task.id,
        task.revision,
        run_id=resumed.id,
        generation=resumed.generation,
        status="accepted",
        invocation_id=child.id,
        execution_epoch=2,
    )
    async with runs.database.engine.connect() as connection:
        assert await accepted_child_invocations(
            connection, {resumed.id}, resumed.development_id
        ) == {child.id: task}
        assert not await accepted_child_invocations(
            connection, {original.id}, original.development_id
        )


async def test_notification_follows_the_resumed_task_without_changing_creation_identity(repository):
    task = await assignment(repository)
    resumed = await repository.change(task.id, task.revision, run_id="run-two", generation=2)
    scheduler = AgentTaskScheduler(
        SimpleNamespace(runs=SimpleNamespace(database=repository.database))
    )
    scheduler.entries = {
        owner: SimpleNamespace(
            repository=repository, parent=SimpleNamespace(run=SimpleNamespace(id=owner))
        )
        for owner in ("run-one", "run-two")
    }
    notify = AsyncMock()
    scheduler.notify = notify
    await scheduler.notify_task(task.id)
    notify.assert_awaited_once_with(resumed.run_id)
    assert (await assignment(repository)).id == task.id


async def test_cancellation_targets_the_current_run_instead_of_an_older_development_entry(
    repository,
):
    task = await assignment(repository)
    current = await repository.change(task.id, task.revision, run_id="run-two", generation=2)
    scheduler = AgentTaskScheduler(
        SimpleNamespace(runs=SimpleNamespace(database=repository.database))
    )
    previous = SimpleNamespace(cancel=AsyncMock())
    active = SimpleNamespace(cancel=AsyncMock(return_value=current))
    scheduler.entries = {
        "run-one": SimpleNamespace(repository=repository, coordinator=previous),
        current.run_id: SimpleNamespace(repository=repository, coordinator=active),
    }
    assert await scheduler.cancel(current.id, current.revision) == current
    previous.cancel.assert_not_awaited()
    active.cancel.assert_awaited_once_with(current.id, current.revision)


async def test_signal_received_during_reconciliation_does_not_wait_for_the_idle_timer():
    started, wake_seen, release, second = (asyncio.Event() for _ in range(4))
    run = SimpleNamespace(id="busy", generation=1, status="running", awaiting_children=False)

    async def status(identifiers):
        wake_seen.set()
        return {run.id: run}

    async def reconcile():
        if not started.is_set():
            started.set()
            await release.wait()
        else:
            second.set()

    scheduler = AgentTaskScheduler(
        SimpleNamespace(
            runs=SimpleNamespace(
                database=object(), get=AsyncMock(return_value=run), control_states=status
            ),
            connections=SimpleNamespace(saver=None),
            controls={},
        )
    )
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(run=run, files=None),
            coordinator=SimpleNamespace(
                lock=asyncio.Lock(),
                scheduling_enabled=True,
                _schedule=AsyncMock(),
                close=AsyncMock(),
            ),
            module_pipeline=SimpleNamespace(reconcile=reconcile),
            repository=SimpleNamespace(list=AsyncMock(return_value=[])),
            child_scope=SimpleNamespace(cancel=AsyncMock()),
        )
    )
    try:
        await asyncio.wait_for(started.wait(), 1)
        await scheduler.notify(run.id)
        await asyncio.wait_for(wake_seen.wait(), 1)
        release.set()
        await asyncio.wait_for(second.wait(), 0.5)
    finally:
        release.set()
        await scheduler.release(run.id, cancelled=True)
        await scheduler.close()
