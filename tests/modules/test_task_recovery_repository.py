"""Interrupted task settlement commits worker fencing and task events together."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.runtime.test_agent_task_coordinator import repository as repository
from tests.runtime.test_agent_task_leases import leases as leases
from zeekagent.adapters.storage.api.agent_task_recovery import AgentTaskRecoveryRepository
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_interruption_settlement_retains_progress_and_fences_the_old_worker(leases):
    tasks, workers, task = leases
    lease = await workers.acquire(task.id)
    task = await tasks.change(task.id, task.revision, status="running", result={"saved": "receipt"})
    recovery = AgentTaskRecoveryRepository(tasks.database)

    saved = await recovery.settle(task, "blocked", {**task.result, "service_shutdown": True})

    assert saved.status == "blocked"
    assert saved.revision == task.revision + 1
    assert saved.result["saved"] == "receipt"
    assert not await workers.valid(task.id, lease.token)
    assert await tasks.get(task.id) == saved


async def test_event_failure_rolls_back_task_state_and_worker_fencing(leases):
    tasks, workers, task = leases
    lease = await workers.acquire(task.id)
    task = await tasks.change(task.id, task.revision, status="running")
    events = await tasks.events(0)
    async with tasks.database.engine.begin() as connection:
        await connection.execute(
            text(
                "CREATE TRIGGER fail_recovery_event BEFORE INSERT ON zeek_agent_task_events "
                "BEGIN SELECT RAISE(ABORT, 'test settlement failure'); END"
            )
        )

    with pytest.raises(IntegrityError, match="test settlement failure"):
        await AgentTaskRecoveryRepository(tasks.database).settle(task, "blocked", task.result)

    assert await tasks.get(task.id) == task
    assert await workers.valid(task.id, lease.token)
    assert await tasks.events(0) == events


async def test_stale_interruption_observation_cannot_fence_a_current_worker(leases):
    tasks, workers, task = leases
    lease = await workers.acquire(task.id)
    current = await tasks.change(task.id, task.revision, status="running")

    with pytest.raises(ServiceError) as failure:
        await AgentTaskRecoveryRepository(tasks.database).settle(task, "blocked", task.result)

    assert failure.value.code == ErrorCode.VERSION_CONFLICT
    assert await tasks.get(task.id) == current
    assert await workers.valid(task.id, lease.token)
