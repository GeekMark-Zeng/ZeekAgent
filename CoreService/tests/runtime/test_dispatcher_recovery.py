"""A lost worker must not strand an active run or stall unrelated dispatch."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import false

from tests.api.test_execution import fragment
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.domain.runs import RunCancel
from zeekagent.modules.service.internal.runtime.dispatcher import RunDispatcher
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.modules.storage.internal.application.message_streams import MessageStreams
from zeekagent.modules.storage.internal.persistence.event_log import EventLog, EventScope


async def wait_for(runs, identifier, status):
    async with asyncio.timeout(5):
        while True:
            committed = runs.database.events_committed
            current = await runs.get(identifier)
            if current.status == status:
                return current
            await committed.wait()


async def test_late_reconciliation_cannot_interrupt_a_different_claim(execution):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    claimed = await runs.claim("current-owner")
    root = await driver.journal.begin_invocation(claimed.id, claimed.generation, "primary")
    await runs.recover_worker(claimed.id, claimed.generation, "previous-owner")
    await runs.recover_worker(claimed.id, claimed.generation + 1, "current-owner")
    assert await runs.get(claimed.id) == claimed
    assert (await ExecutionReads(runs.database).invocation(root.id)).status == "running"


@pytest.mark.parametrize("crash", [RuntimeError, asyncio.CancelledError])
async def test_interrupted_worker_settles_only_its_own_partial_output_without_restart(
    execution, monkeypatch, crash
):
    runs, driver, session, requests, *_ = execution
    accepted = await accept(runs, session)
    streams = MessageStreams(runs.database)
    attempts = []

    async def interrupted(run):
        root = await driver.journal.begin_invocation(run.id, run.generation, "root")
        attempt = await driver.journal.begin_attempt(root.id, "model", kind="model")
        partial = await streams.open(attempt.id)
        await streams.append(attempt.id, [fragment("fragment", "Partial response")])
        attempts.append((root.id, partial.id))
        raise crash("private worker details")

    monkeypatch.setattr(driver, "execute", interrupted)
    dispatcher = RunDispatcher(runs, driver, max_workers=1)
    await dispatcher.start()
    try:
        recovered = await wait_for(runs, accepted.id, "recovery_required")
        assert len(attempts) == 1 and not requests
        invocation_id, message_id = attempts[0]
        reads = ExecutionReads(runs.database)
        assert (await reads.invocation(invocation_id)).status == "failed"
        message = await runs.history.get_message(message_id)
        assert message.status == "failed" and message.content_blocks[0].text == "Partial response"
        assert recovered.usage.total_tokens is None
        scope = EventScope(run_id=accepted.id)
        log = EventLog(runs.database)
        cursor = await log.start(scope, cursor=None, initial="replay")
        events = (await log.read(scope, cursor)).events
        assert sum(event.type == "recovery.required" for event in events) == 1
        assert "private worker details" not in str(events)
    finally:
        await dispatcher.stop()


async def test_failed_managed_controls_leave_cancellation_and_gated_foreground_work_available(
    execution,
):
    runs, driver, session, requests, *_ = execution
    managed = AsyncMock()
    managed.process_controls.side_effect = RuntimeError("control unavailable")
    cancelled = await accept(runs, session, "cancel")
    allowed = await accept(runs, session, "foreground")

    async def foreground_only(connection, kind):
        return None if kind == "foreground" else false()

    runs.claim_gate = foreground_only
    dispatcher = RunDispatcher(runs, driver, max_workers=1, managed=managed)
    await dispatcher.start()
    try:
        await runs.cancel(
            cancelled.id,
            RunCancel(expected_version=cancelled.version, expected_generation=cancelled.generation),
            cancelled.version,
            "cancel-first",
        )
        dispatcher.notify()
        await wait_for(runs, cancelled.id, "cancelled")
        await wait_for(runs, allowed.id, "succeeded")
        assert len(requests) == 1
        managed.try_prepare.assert_not_called()
    finally:
        await dispatcher.stop()
