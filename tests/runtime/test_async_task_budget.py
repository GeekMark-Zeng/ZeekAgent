"""Background child execution has no cumulative wall-clock deadline."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler import (
    AgentTaskScheduler,
)


@pytest.mark.parametrize("elapsed_ms", [7_200_000, 86_400_000])
async def test_long_child_wait_keeps_scheduling_and_accounting_elapsed_time(
    monkeypatch, elapsed_ms
):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.resume_scope_tasks",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.current_scope",
        AsyncMock(return_value=None),
    )
    observed = asyncio.Event()
    run = SimpleNamespace(
        id="run", status="running", generation=1, awaiting_children=True, elapsed_ms=elapsed_ms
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
        controls={},
        processes=SimpleNamespace(stop_run=AsyncMock()),
        connections=SimpleNamespace(saver=object()),
    )
    wakeup = AsyncMock(side_effect=signal)
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler.queue_task_wakeup",
        wakeup,
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.application.task_message_delivery.confirm_pending_messages",
        AsyncMock(),
    )
    scheduler = AgentTaskScheduler(driver)
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(
                run=run,
                file_lock=asyncio.Lock(),
                configuration=SimpleNamespace(limits={}),
            ),
            coordinator=SimpleNamespace(
                workers={},
                lock=asyncio.Lock(),
                scheduling_enabled=True,
                close=AsyncMock(),
                _schedule=AsyncMock(),
            ),
            child_scope=SimpleNamespace(cancel=AsyncMock()),
            module_pipeline=SimpleNamespace(reconcile=AsyncMock()),
            delegation=SimpleNamespace(capacity=asyncio.Semaphore(2)),
            repository=SimpleNamespace(list=AsyncMock(return_value=[])),
        )
    )
    driver.controls.clear()
    try:
        await asyncio.wait_for(observed.wait(), 2)
        wakeup.assert_awaited_once()
        driver.runs.account_active_time.assert_awaited_once()
        driver.runs.set_waiting.assert_not_awaited()
        driver.processes.stop_run.assert_not_awaited()
    finally:
        await scheduler.close()
