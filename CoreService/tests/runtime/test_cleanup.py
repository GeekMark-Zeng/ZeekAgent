"""Repeated graph cancellation must wait for durable cleanup before returning."""

import asyncio

import pytest

from zeekagent.modules.contracts.internal.runtime.cleanup import complete_cleanup


async def test_repeated_cancellation_waits_for_cleanup_and_preserves_cancellation():
    entered, release = asyncio.Event(), asyncio.Event()
    records = []

    async def cleanup():
        entered.set()
        await release.wait()
        records.append("finished")

    owner = asyncio.create_task(complete_cleanup(cleanup()))
    await entered.wait()
    owner.cancel()
    await asyncio.sleep(0)
    owner.cancel()
    await asyncio.sleep(0)
    assert not owner.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await owner
    assert records == ["finished"]


@pytest.mark.parametrize("failure_ready", [False, True])
async def test_owner_cancellation_retains_concurrent_cleanup_failure_as_cause(failure_ready):
    entered, release = asyncio.Event(), asyncio.Event()
    failure = OSError("commit failed")

    async def cleanup():
        entered.set()
        await release.wait()
        raise failure

    owner = asyncio.create_task(complete_cleanup(cleanup()))
    await entered.wait()
    if failure_ready:
        release.set()
    owner.cancel("request closed")
    if not failure_ready:
        await asyncio.sleep(0)
        assert not owner.done()
        release.set()
    with pytest.raises(asyncio.CancelledError, match="request closed") as interrupted:
        await owner
    assert owner.cancelled()
    assert interrupted.value.__cause__ is failure
