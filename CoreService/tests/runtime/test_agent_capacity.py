"""Nested work cooperatively shares the same bounded dispatch capacity."""

import asyncio

import pytest

from zeekagent.modules.agent.internal.runtime.agent_capacity import agent_capacity


async def test_parallel_children_share_one_slot_and_restore_the_parent_slot():
    capacity = asyncio.Semaphore(1)
    active, peak, completed = 0, 0, []

    async def child(index):
        nonlocal active, peak
        async with agent_capacity(capacity):
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            completed.append(index)
            active -= 1

    async with asyncio.timeout(3), agent_capacity(capacity):
        await asyncio.gather(*(child(index) for index in range(4)))
        assert capacity.locked()
    assert sorted(completed) == [0, 1, 2, 3]
    assert peak == 1 and not capacity.locked()


async def test_cancelling_nested_work_does_not_leak_capacity():
    capacity = asyncio.Semaphore(1)
    started = asyncio.Event()

    async def child():
        async with agent_capacity(capacity):
            started.set()
            await asyncio.Future()

    async def parent():
        async with agent_capacity(capacity):
            await child()

    task = asyncio.create_task(parent())
    await asyncio.wait_for(started.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3)
    async with asyncio.timeout(3), agent_capacity(capacity):
        assert capacity.locked()
    assert not capacity.locked()
