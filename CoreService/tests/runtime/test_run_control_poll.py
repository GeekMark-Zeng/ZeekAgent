"""A busy graph must not delay or disable another graph's cancellation check."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_task_constraint_lifecycle import steer
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunCancel
from zeekagent.modules.agent.internal.runtime.run_control_poll import RunControlPoll


async def test_active_run_control_tracks_input_and_cancellation_separately(execution):
    runs, driver, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("monitor")
    state = await driver.control_poll.wait(run.id)
    assert state.status == "running" and not state.has_pending_input
    await steer(runs, run, "Inspect the balance.", "request-balance")
    states = await runs.control_states([run.id, "absent-run"])
    assert set(states) == {run.id}
    assert states[run.id].generation == run.generation and states[run.id].has_pending_input
    current = await runs.get(run.id)
    await runs.cancel(
        run.id,
        RunCancel(expected_version=current.version, expected_generation=current.generation),
        current.version,
        "cancel-monitor",
    )
    assert (await driver.control_poll.wait(run.id)).status == "cancelling"


async def test_cancelled_waiter_cannot_drop_a_peer_or_join_a_later_snapshot():
    first_read, release = asyncio.Event(), asyncio.Event()
    reads = []

    async def statuses(identifiers):
        reads.append(set(identifiers))
        if len(reads) == 1:
            first_read.set()
            await release.wait()
        return {run_id: "snapshot-" + run_id for run_id in identifiers}

    poll = RunControlPoll(SimpleNamespace(control_states=statuses))
    leaving = asyncio.create_task(poll.wait("leaving"))
    peer = asyncio.create_task(poll.wait("peer"))
    try:
        await asyncio.wait_for(first_read.wait(), 1)
        leaving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await leaving
        assert await asyncio.wait_for(poll.wait("later"), 1) == "snapshot-later"
    finally:
        release.set()
        await asyncio.gather(leaving, peer, return_exceptions=True)
    assert await peer == "snapshot-peer"
    assert reads == [{"leaving", "peer"}, {"later"}]


async def test_busy_database_does_not_terminate_the_cancellation_monitor():
    attempts = 0

    async def statuses(identifiers):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ServiceError(ErrorCode.CAPACITY_EXCEEDED, "Pool busy.", 503, retryable=True)
        return {identifier: "cancelling" for identifier in identifiers}

    poll = RunControlPoll(SimpleNamespace(control_states=statuses))
    assert await asyncio.wait_for(poll.wait("cancelled-run"), 1) == "cancelling"
