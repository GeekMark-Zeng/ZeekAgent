"""Internal child waits retain the user's explicit continuation runtime window."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.runtime.agent_task_scheduler import AgentTaskScheduler


@pytest.mark.parametrize("prior_ms,paused", [(500, False), (800, True)])
async def test_child_wait_uses_continuation_origin_and_keeps_prior_handoff_time(
    monkeypatch, prior_ms, paused
):
    observed = asyncio.Event()
    run = SimpleNamespace(
        id="run", status="running", generation=1, awaiting_children=True, elapsed_ms=5300
    )

    async def signal(*args, **kwargs):
        observed.set()

    driver = SimpleNamespace(
        runs=SimpleNamespace(
            database=object(),
            get=AsyncMock(return_value=run),
            account_active_time=AsyncMock(return_value=run),
            set_waiting=AsyncMock(side_effect=signal),
            finish=AsyncMock(),
        ),
        controls={"run": SimpleNamespace(active_origin_ms=5000)},
        processes=SimpleNamespace(stop_run=AsyncMock()),
        connections=SimpleNamespace(saver=object()),
    )
    wakeup = AsyncMock(side_effect=signal)
    monkeypatch.setattr(
        "zeekagent.runtime.agent_task_scheduler.pending_handoff", AsyncMock(return_value=False)
    )
    monkeypatch.setattr("zeekagent.runtime.agent_task_scheduler.queue_task_wakeup", wakeup)
    monkeypatch.setattr(
        "zeekagent.application.task_message_delivery.confirm_pending_messages", AsyncMock()
    )
    scheduler = AgentTaskScheduler(driver)
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(
                run=run,
                file_lock=asyncio.Lock(),
                configuration=SimpleNamespace(
                    limits={"run_active_seconds": 1}, prior_active_ms=prior_ms
                ),
            ),
            coordinator=SimpleNamespace(
                workers={},
                lock=asyncio.Lock(),
                scheduling_enabled=True,
                close=AsyncMock(),
                _schedule=AsyncMock(),
            ),
            child_scope=SimpleNamespace(cancel=AsyncMock()),
            delegation=SimpleNamespace(capacity=asyncio.Semaphore(2)),
            repository=SimpleNamespace(list=AsyncMock(return_value=[])),
        )
    )
    driver.controls.clear()
    try:
        await asyncio.wait_for(observed.wait(), 2)
        if paused:
            driver.runs.set_waiting.assert_awaited_once()
            wakeup.assert_not_awaited()
        else:
            wakeup.assert_awaited_once()
            driver.runs.set_waiting.assert_not_awaited()
    finally:
        await scheduler.close()
