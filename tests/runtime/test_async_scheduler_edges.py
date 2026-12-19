"""Slow coordination in one conversation must not block coordination in another."""

import asyncio
import gc
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from weakref import ref

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.agent_tasks import (
    AgentTaskService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler import (
    AgentTaskScheduler,
)
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox import AgentTaskMailbox
from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
    AgentTaskRepository,
)
from zeekagent.domain.agent_tasks import AgentTaskMessageCreate
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic


async def test_quickly_finished_runs_can_be_collected_while_the_scheduler_remains_online():
    class RunId(str):
        pass

    async def finish(**_):
        pass

    scheduler = AgentTaskScheduler(SimpleNamespace(runs=SimpleNamespace(database=object())))

    async def finish_before_first_tick(identifier):
        scheduler.attach(
            SimpleNamespace(
                parent=SimpleNamespace(run=SimpleNamespace(id=identifier)),
                coordinator=SimpleNamespace(close=finish),
                child_scope=SimpleNamespace(cancel=finish),
            )
        )
        await scheduler.release(identifier, cancelled=False)
        await scheduler.release(identifier, cancelled=True)
        return ref(identifier)

    try:
        completed = [await finish_before_first_tick(RunId(f"round-{i}")) for i in range(64)]
        await scheduler.tick()
        gc.collect()
        assert sum(reference() is not None for reference in completed) == 0
    finally:
        await scheduler.close()


async def test_overlapping_releases_close_the_child_scope_once():
    entered, allow_close = asyncio.Event(), asyncio.Event()

    async def close(**_):
        entered.set()
        await allow_close.wait()

    coordinator = SimpleNamespace(close=AsyncMock(side_effect=close))
    child = SimpleNamespace(cancel=AsyncMock())
    runs = SimpleNamespace(
        database=object(), get=AsyncMock(return_value=SimpleNamespace(status="completed"))
    )
    scheduler = AgentTaskScheduler(SimpleNamespace(runs=runs))
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(run=SimpleNamespace(id="run")),
            coordinator=coordinator,
            child_scope=child,
        )
    )
    first = asyncio.create_task(scheduler.release("run", cancelled=False))
    second = asyncio.create_task(scheduler.release("run", cancelled=True))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        assert not first.done() and not second.done()
    finally:
        allow_close.set()
        await asyncio.gather(first, second)
        await scheduler.close()
    coordinator.close.assert_awaited_once()
    child.cancel.assert_awaited_once()


async def test_run_released_while_its_status_is_being_read_is_not_restarted():
    read_started, finish_read = asyncio.Event(), asyncio.Event()
    run = SimpleNamespace(id="finished-run", generation=1, status="cancelling")

    async def read(identifiers):
        read_started.set()
        await finish_read.wait()
        return {identifier: run for identifier in identifiers}

    runs = SimpleNamespace(
        database=object(), get=AsyncMock(return_value=run), control_states=read, finish=AsyncMock()
    )
    processes = SimpleNamespace(stop_run=AsyncMock())
    scheduler = AgentTaskScheduler(SimpleNamespace(runs=runs, controls={}, processes=processes))
    entry = SimpleNamespace(
        parent=SimpleNamespace(run=run),
        coordinator=SimpleNamespace(close=AsyncMock()),
        child_scope=SimpleNamespace(cancel=AsyncMock()),
    )
    scheduler.entries[run.id] = entry
    scheduler.next_reconcile[run.id] = asyncio.get_running_loop().time() + 10
    tick = asyncio.create_task(scheduler.tick())
    try:
        await asyncio.wait_for(read_started.wait(), 1)
        await scheduler.release(run.id, cancelled=True)
        finish_read.set()
        await tick
        await asyncio.gather(*scheduler.controllers.values())
        processes.stop_run.assert_not_awaited()
        runs.finish.assert_not_awaited()
    finally:
        finish_read.set()
        await tick
        await scheduler.close()


@pytest.mark.parametrize("signal", ["notification", "external_failure"])
async def test_a_late_task_signal_does_not_retain_an_unattached_run(signal):
    class RunId(str):
        pass

    scheduler = AgentTaskScheduler(SimpleNamespace(runs=SimpleNamespace(database=object())))

    async def deliver():
        identifier = RunId("released")
        if signal == "notification":
            await scheduler.notify(identifier)
        else:
            await scheduler.external_failure(
                identifier,
                Diagnostic(
                    code="provider_unavailable", severity="error", message="Provider unavailable."
                ),
            )
        return ref(identifier)

    reference = await deliver()
    await scheduler.tick()
    gc.collect()
    assert reference() is None


async def test_external_failure_still_pauses_the_attached_run(monkeypatch):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.current_scope",
        AsyncMock(return_value=None),
    )
    paused = asyncio.Event()
    run = SimpleNamespace(id="active", generation=2, status="running", phases=[])

    async def set_waiting(identifier, generation, status, reason):
        assert (identifier, generation, status, reason) == (
            "active",
            2,
            "paused",
            "Provider unavailable.",
        )
        run.status = status
        paused.set()

    driver = SimpleNamespace(
        runs=SimpleNamespace(
            database=object(), get=AsyncMock(return_value=run), set_waiting=set_waiting
        ),
        controls={},
        processes=SimpleNamespace(stop_run=AsyncMock()),
        journal=SimpleNamespace(phase=AsyncMock()),
    )
    scheduler = AgentTaskScheduler(driver)
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(run=run),
            coordinator=SimpleNamespace(close=AsyncMock()),
            child_scope=SimpleNamespace(cancel=AsyncMock()),
            repository=SimpleNamespace(list=AsyncMock(return_value=[])),
        )
    )
    try:
        await scheduler.external_failure(
            run.id,
            Diagnostic(
                code="provider_unavailable", severity="error", message="Provider unavailable."
            ),
        )
        await asyncio.wait_for(paused.wait(), 1)
        driver.processes.stop_run.assert_awaited_once_with("active")
    finally:
        await scheduler.close()


async def test_unchanged_runs_skip_expensive_reconciliation_but_notifications_are_immediate(
    monkeypatch,
):
    driver = SimpleNamespace(
        runs=SimpleNamespace(
            database=object(),
            control_states=AsyncMock(
                side_effect=lambda ids: {i: SimpleNamespace(status="running") for i in ids}
            ),
        )
    )
    scheduler = AgentTaskScheduler(driver)
    scheduler.entries = {"one": object(), "two": object()}
    reconcile = AsyncMock()
    monkeypatch.setattr(scheduler, "_tick_run", reconcile)
    await scheduler.tick()
    await asyncio.gather(*scheduler.controllers.values())
    assert reconcile.await_count == 2
    await scheduler.tick()
    assert reconcile.await_count == 2
    await scheduler.notify("one")
    await scheduler.tick()
    await asyncio.gather(*scheduler.controllers.values())
    assert [call.args[0] for call in reconcile.await_args_list] == ["one", "two", "one"]
    # A missed event is recovered by the slow reconciliation fallback.
    scheduler.next_reconcile["two"] = 0
    await scheduler.tick()
    await asyncio.gather(*scheduler.controllers.values())
    assert reconcile.await_args_list[-1].args[0] == "two"


@pytest.mark.parametrize("cancel_during_drain", [False, True])
async def test_draining_one_run_does_not_delay_another_runs_completion(
    monkeypatch, cancel_during_drain
):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.resume_scope_tasks",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.current_scope",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.application.task_message_delivery.confirm_pending_messages",
        AsyncMock(),
    )
    drain_started = asyncio.Event()
    release_drain = asyncio.Event()
    other_coordinated = asyncio.Event()
    cancelled = asyncio.Event()
    records = {
        name: SimpleNamespace(
            id=name, status="running", generation=1, awaiting_children=True, elapsed_ms=0
        )
        for name in ("draining-run", "independent-run")
    }
    driver = SimpleNamespace(
        runs=SimpleNamespace(
            database=object(),
            get=AsyncMock(side_effect=lambda identifier: records[identifier]),
            control_states=AsyncMock(side_effect=lambda ids: {i: records[i] for i in ids}),
            account_active_time=AsyncMock(side_effect=lambda identifier, _: records[identifier]),
            set_waiting=AsyncMock(),
            finish=AsyncMock(),
        ),
        controls={},
        processes=SimpleNamespace(stop_run=AsyncMock()),
        connections=SimpleNamespace(saver=object()),
    )

    async def finish(identifier, generation, status, reason=None):
        records[identifier].status = status
        if identifier == "draining-run" and status == "cancelled":
            cancelled.set()

    driver.runs.finish = finish

    async def drain_pipeline():
        drain_started.set()
        await release_drain.wait()

    async def queue_wakeup(runs, saver, identifier):
        if identifier == "independent-run":
            other_coordinated.set()
        return True

    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler.queue_task_wakeup",
        queue_wakeup,
    )
    scheduler = AgentTaskScheduler(driver)
    for identifier in records:
        coordinator = SimpleNamespace(
            workers={},
            lock=asyncio.Lock(),
            scheduling_enabled=True,
            allow_verification=True,
            close=AsyncMock(),
            _schedule=AsyncMock(),
        )
        scheduler.attach(
            SimpleNamespace(
                parent=SimpleNamespace(
                    run=records[identifier],
                    file_lock=asyncio.Lock(),
                    configuration=SimpleNamespace(limits={}),
                ),
                coordinator=coordinator,
                child_scope=SimpleNamespace(cancel=AsyncMock()),
                delegation=SimpleNamespace(capacity=asyncio.Semaphore(2)),
                repository=SimpleNamespace(list=AsyncMock(return_value=[])),
                module_pipeline=SimpleNamespace(
                    reconcile=drain_pipeline if identifier == "draining-run" else AsyncMock()
                ),
            )
        )
    try:
        await asyncio.wait_for(drain_started.wait(), 2)
        await asyncio.wait_for(other_coordinated.wait(), 1)
        assert not release_drain.is_set()
        if cancel_during_drain:
            records["draining-run"].status = "cancelling"
            await scheduler.notify("draining-run")
            await asyncio.wait_for(cancelled.wait(), 3)
            assert not release_drain.is_set()
    finally:
        release_drain.set()
        await scheduler.close()


async def test_unknown_effects_surface_recovery_instead_of_waiting_forever(monkeypatch):
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.resume_scope_tasks",
        AsyncMock(),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_scope_guard.current_scope",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.application.task_message_delivery.confirm_pending_messages",
        AsyncMock(),
    )
    recovery_visible = asyncio.Event()
    current = SimpleNamespace(
        id="uncertain-run",
        status="running",
        generation=1,
        awaiting_children=True,
        elapsed_ms=0,
        phases=[],
    )

    async def transition(identifier, generation, status, reason=None):
        current.status = status
        if status == "recovery_required":
            recovery_visible.set()
        return current

    driver = SimpleNamespace(
        runs=SimpleNamespace(
            database=object(),
            get=AsyncMock(return_value=current),
            account_active_time=AsyncMock(return_value=current),
            set_waiting=transition,
            finish=transition,
        ),
        controls={},
        processes=SimpleNamespace(stop_run=AsyncMock()),
        connections=SimpleNamespace(saver=object()),
        journal=SimpleNamespace(phase=AsyncMock()),
    )
    monkeypatch.setattr(
        "zeekagent.adapters.engines.langgraph.agent.internal.tasks.agent_task_scheduler.queue_task_wakeup",
        AsyncMock(
            side_effect=ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile a child write.",
                409,
                details={"operation_id": "uncertain-write"},
            )
        ),
    )
    scheduler = AgentTaskScheduler(driver)
    scheduler.attach(
        SimpleNamespace(
            parent=SimpleNamespace(
                run=current,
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
            delegation=SimpleNamespace(capacity=asyncio.Semaphore(2)),
            repository=SimpleNamespace(list=AsyncMock(return_value=[])),
            module_pipeline=SimpleNamespace(reconcile=AsyncMock()),
        )
    )
    try:
        await asyncio.wait_for(recovery_visible.wait(), 1)
        assert current.status == "recovery_required"
        phase = driver.journal.phase.await_args.args[2]
        assert phase.details["diagnostic"]["code"] == "task_coordination_failed"
    finally:
        await scheduler.close()


async def test_human_question_does_not_wait_for_a_background_model_to_finish(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    release_child = asyncio.Event()
    child_started = asyncio.Event()
    question_requested = asyncio.Event()
    parent_calls = 0

    async def respond(payload):
        nonlocal parent_calls
        if "Do not assume access to the parent conversation" in json.dumps(payload["messages"][0]):
            child_started.set()
            await release_child.wait()
            return chat_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Investigate a separate interface",
                            "acceptance_criteria": ["Return supported findings"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        await child_started.wait()
        question_requested.set()
        return tool_stream([("ask_user", {"prompt": "Which interface should remain public?"})])

    transport(execution, respond)
    runner = asyncio.create_task(driver.execute(await runs.claim("human-pause")))
    try:
        await asyncio.wait_for(question_requested.wait(), 20)
        await asyncio.wait_for(asyncio.shield(runner), 3)
        current = await runs.get(accepted.id)
        assert current.status == "waiting_input"
        assert not release_child.is_set()
        questions = await RunCollectionService(runs.database).page(
            current.id, "questions", limit=50, cursor=None, snapshot_cursor=None
        )
        assert len(questions.items) == 1
        tasks = await AgentTaskRepository(runs.database, current.development_id).list()
        assert len(tasks) == 1
        assert tasks[0].status == "blocked"
        assert tasks[0].result["parent_waiting"]
    finally:
        release_child.set()
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await driver.task_scheduler.close()


async def test_message_accepted_during_final_model_is_delivered_before_task_completion(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    repository = AgentTaskRepository(runs.database, accepted.development_id)
    final_started = asyncio.Event()
    release_final = asyncio.Event()
    message_seen = asyncio.Event()
    parent_calls = 0
    child_calls = 0

    async def respond(payload):
        nonlocal parent_calls, child_calls
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            child_calls += 1
            if child_calls == 1:
                final_started.set()
                await release_final.wait()
            elif "The stable API name is corrected_v2" in str(payload["messages"]):
                message_seen.set()
            return chat_stream()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Investigate the public interface",
                            "acceptance_criteria": ["Return a supported summary"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    runner = asyncio.create_task(driver.execute(await runs.claim("late-mail")))
    try:
        await asyncio.wait_for(final_started.wait(), 20)
        await asyncio.wait_for(asyncio.shield(runner), 3)
        task = (await repository.list())[0]
        result = await AgentTaskService(runs.database).send(
            task.id,
            AgentTaskMessageCreate(
                expected_revision=task.revision,
                expected_generation=task.generation,
                client_message_id="late-final-fact",
                kind="clarification",
                content="The stable API name is corrected_v2",
            ),
            "late-final-fact",
            task.revision,
        )
        assert result.status_code == 200
        release_final.set()
        await asyncio.wait_for(message_seen.wait(), 5)
        cursor = (await repository.events(0))["cursor"]
        if (await repository.get(task.id)).status != "succeeded":
            await driver.task_scheduler.entries[accepted.id].coordinator.wait(cursor, 5)
        assert (await repository.get(task.id)).status == "succeeded"
        assert len(await repository.list()) == 1
        assert child_calls == 2
        messages = await AgentTaskMailbox(repository).poll(task.id)
        assert len(messages.items) == 1 and messages.items[0].delivered
    finally:
        release_final.set()
        if not runner.done():
            runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
        await driver.task_scheduler.close()
