"""Durable worker fencing never turns expiration into proof of settled effects."""

from datetime import timedelta

import pytest

from tests.runtime.test_agent_task_coordinator import contract
from tests.runtime.test_agent_task_coordinator import repository as repository
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.agent_task_lease_gate import (
    TaskLeaseGate,
    configuration_lease,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_leases import TaskLeaseStore
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def leases(repository):
    async with repository.database.engine.begin() as connection:
        await connection.run_sync(agent_task_leases.create)
    task = await repository.create("task", contract("owned"), "run-1", 1)
    return repository, TaskLeaseStore(repository.database, "worker-one"), task


async def test_another_worker_cannot_steal_live_or_expired_unsettled_lease(leases):
    repository, first, task = leases
    now = utc_now()
    lease = await first.acquire(task.id, now=now)
    second = TaskLeaseStore(repository.database, "worker-two")
    assert await second.acquire(task.id, now=now) is None
    with pytest.raises(ServiceError) as error:
        await second.acquire(task.id, now=now + timedelta(seconds=90))
    assert error.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
    assert await first.valid(task.id, lease.token, now=now)


async def test_reconciled_expired_lease_fences_previous_worker(leases):
    repository, first, task = leases
    now = utc_now()
    lease = await first.acquire(task.id, now=now)
    second = TaskLeaseStore(repository.database, "worker-two")
    recovered = await second.acquire(task.id, now=now + timedelta(seconds=90), reconciled=True)
    assert recovered.token > lease.token
    assert not await first.renew(task.id, lease.token)
    assert not await first.valid(task.id, lease.token)
    assert await second.valid(task.id, recovered.token, now=now + timedelta(seconds=90))


async def test_settled_release_retains_monotonic_fencing_token(leases):
    _, store, task = leases
    first = await store.acquire(task.id)
    await store.release(task.id, first.token)
    second = await store.acquire(task.id)
    assert second.token > first.token
    assert not await store.valid(task.id, first.token)


@pytest.mark.parametrize("channel", ["model", "tool"])
async def test_a_late_handler_result_cannot_enter_a_replacement_workers_checkpoint(leases, channel):
    repository, store, task = leases
    lease = await store.acquire(task.id)
    configuration = RunConfiguration(
        model_ref=None,
        execution_mode="trusted_local",
        workspace_id=None,
        context_epoch=0,
        limits={},
        delegation_task_id=task.id,
        delegation_worker_owner=store.owner,
        delegation_worker_token=lease.token,
    )
    gate = TaskLeaseGate(repository.database, configuration)
    invoked = False

    async def late_result(request):
        nonlocal invoked
        invoked = True
        await store.release(task.id, lease.token)
        assert await TaskLeaseStore(repository.database, "replacement").acquire(task.id)
        return "stale output must not be checkpointed"

    handler = gate.awrap_model_call if channel == "model" else gate.awrap_tool_call
    with pytest.raises(ServiceError) as error:
        await handler(None, late_result)
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    assert error.value.details["recovery_required"] is True
    assert invoked


@pytest.mark.parametrize("missing", ["owner", "token", "task", "both_worker_fields"])
def test_partial_background_worker_identity_is_rejected(missing):
    configuration = RunConfiguration(
        model_ref=None,
        execution_mode="trusted_local",
        workspace_id=None,
        context_epoch=0,
        limits={},
        delegation_task_id=None if missing == "task" else "task-id",
        delegation_worker_owner=None if missing in {"owner", "both_worker_fields"} else "worker-id",
        delegation_worker_token=None if missing in {"token", "both_worker_fields"} else 1,
    )
    with pytest.raises(ServiceError) as error:
        configuration_lease(configuration)
    assert error.value.details["recovery_required"] is True
