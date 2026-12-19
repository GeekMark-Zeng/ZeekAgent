"""Run admission, scheduling, steering, and recovery preserve persistent invariants."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from zeekagent.adapters.engines.langgraph.agent.internal.application.runs import RunService
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.api.run_repository import RunInputBoundary, read_input_boundary
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence import run_tables as tables
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate, SessionPatch, UserInput
from zeekagent.domain.runs import RunCancel, RunInputCreate, TurnCreate
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    connections = Connections(AppSettings(data_dir=tmp_path))
    await connections.open()
    assert connections.business is not None
    try:
        yield connections.business
    finally:
        await connections.close()


@pytest.fixture
def runs(database, tmp_path):
    return RunService(database, AppSettings(data_dir=tmp_path))


def user_input(text="Please explain this module."):
    return UserInput.model_validate({"content_blocks": [{"type": "text", "text": text}]})


async def session(database, key="session"):
    result = await ResourceService(database).create_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local"), key
    )
    return result.body["id"]


async def enqueue(runs, session_id, key="turn"):
    return await runs.create_turn(session_id, TurnCreate(input=user_input()), key)


async def test_pause_reason_survives_reload_and_snapshot(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    reason = "The provider request timed out. Check connectivity and retry."
    await runs.set_waiting(active.id, active.generation, "paused", reason)
    assert (await runs.get(active.id)).model_dump().get("reason") == reason
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
        RunSnapshotService,
    )

    assert (await RunSnapshotService(database).capture(active.id)).run.reason == reason


async def test_missing_run_reason_uses_latest_parent_failure_not_child_failure(database, runs):
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_snapshots import (
        RunSnapshotService,
    )
    from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
    from zeekagent.domain.models import Diagnostic

    await enqueue(runs, await session(database))
    active = await runs.claim("worker")
    journal = ExecutionJournal(database)
    parent = await journal.begin_invocation(active.id, active.generation, "parent")
    child = await journal.begin_invocation(
        active.id, active.generation, "child", kind="subagent", parent_id=parent.id
    )
    graph = await journal.begin_attempt(parent.id, "main-graph", kind="graph")
    await journal.finish_attempt(
        graph.id,
        "failed",
        error=Diagnostic(code="model_timeout", message="Current parent error", severity="error"),
    )
    graph = await journal.begin_attempt(child.id, "child-graph", kind="graph")
    await journal.finish_attempt(
        graph.id,
        "failed",
        error=Diagnostic(code="model_request_invalid", message="Child error", severity="error"),
    )
    await runs.finish(active.id, active.generation, "failed")
    assert (await runs.get(active.id)).model_dump().get("reason") == "Current parent error"
    assert (
        await RunSnapshotService(database).capture(active.id)
    ).run.reason == "Current parent error"


async def test_turn_and_queued_run_are_created_once_with_raw_history(database, runs):
    session_id = await session(database)
    results = await asyncio.gather(*[enqueue(runs, session_id) for _ in range(6)])
    assert all(result == results[0] for result in results)
    assert_design_schema("RunAccepted", results[0].body)
    run = await runs.get(results[0].body["run_id"])
    assert_design_schema("Run", run.model_dump(mode="json"))
    assert run.status == "queued"
    turn = await HistoryService(database).get_turn(run.turn_id)
    assert turn.effective_run_id == run.id
    assert turn.ordinal == 1
    assert turn.input == user_input()
    log = EventLog(database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    assert len(events) == 1
    assert_design_schema("ServerEvent", events[0].model_dump(mode="json"))


async def test_concurrent_claims_hold_one_slot_per_session_in_fifo_order(database, runs):
    first_session = await session(database, "one")
    second_session = await session(database, "two")
    first = await enqueue(runs, first_session, "one")
    queued = await enqueue(runs, first_session, "two")
    other = await enqueue(runs, second_session, "three")
    claimed = await asyncio.gather(*[runs.claim(f"worker-{index}") for index in range(6)])
    active = [run for run in claimed if run is not None]
    assert {run.id for run in active} == {first.body["run_id"], other.body["run_id"]}
    current_session = await ResourceService(database).get_session(first_session)
    assert current_session.active_run_id == first.body["run_id"]
    assert current_session.version == 2
    await runs.finish(first.body["run_id"], 1, "succeeded")
    assert (await runs.claim("next")).id == queued.body["run_id"]


async def test_reject_busy_does_not_create_a_turn_or_act_as_steering(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(
            session_id, TurnCreate(input=user_input(), busy_action="reject"), "busy"
        )
    assert error.value.code == ErrorCode.SESSION_BUSY
    assert error.value.details["active_run_id"] == active.id
    assert (await runs.get(active.id)).generation == 1
    assert not (await runs.get(active.id)).pending_input_ids


async def test_run_configuration_does_not_change_with_session_defaults(database, runs):
    session_id = await session(database)
    first = await enqueue(runs, session_id, "first")
    await ResourceService(database).update_session(
        session_id, SessionPatch(model_ref="provider/new-model"), 1
    )
    second = await enqueue(runs, session_id, "second")
    old = await runs.configuration(first.body["run_id"])
    new = await runs.configuration(second.body["run_id"])
    assert old.model_ref is None
    assert new.model_ref == "provider/new-model"
    assert (await runs.get(first.body["run_id"])).config_digest != (
        await runs.get(second.body["run_id"])
    ).config_digest


async def test_cancel_is_versioned_and_late_completion_cannot_restart_the_run(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    request = RunCancel(expected_version=active.version, expected_generation=1)
    accepted = await runs.cancel(active.id, request, active.version, "cancel")
    assert accepted.body["status"] == "cancelling"
    assert await runs.cancel(active.id, request, active.version, "cancel") == accepted
    with pytest.raises(ServiceError) as error:
        await runs.finish(active.id, 1, "succeeded")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    cancelled = await runs.finish(active.id, 1, "cancelled")
    assert cancelled.status == "cancelled"
    assert (await runs.finish(active.id, 1, "succeeded")).status == "cancelled"
    assert (await ResourceService(database).get_session(session_id)).active_run_id is None


async def test_steering_is_pending_until_boundary_and_is_applied_once(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    inputs = RunInputService(database)
    request = RunInputCreate(
        kind="steer", input=user_input("Only review the public API."), expected_generation=1
    )
    result = await inputs.submit(active.id, request, active.version, "steer")
    assert result.body["status"] == "pending"
    current = await runs.get(active.id)
    assert current.generation == 1
    async with database.engine.connect() as connection:
        assert await read_input_boundary(connection, active.id) == RunInputBoundary(
            current.version, "running", 1, "native"
        )
    with pytest.raises(ServiceError, match="Pending input"):
        await runs.finish(active.id, 1, "succeeded")
    boundary = await inputs.boundary(active.id, 1)
    assert boundary.run.generation == 2
    assert not boundary.run.pending_input_ids
    async with database.engine.connect() as connection:
        assert await read_input_boundary(connection, active.id) == RunInputBoundary(
            boundary.run.version, "running", 2, None
        )
    assert [item.id for item in boundary.applied_inputs] == [result.body["id"]]
    assert boundary.applied_inputs[0].applied_generation == 2
    assert not (await inputs.boundary(active.id, 2)).applied_inputs
    assert await inputs.submit(active.id, request, active.version, "steer") == result
    with pytest.raises(ServiceError) as error:
        await inputs.boundary(active.id, 1)
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    messages = await HistoryService(database).list_messages(
        session_id, limit=20, cursor=None, snapshot_cursor=None, role="user", invocation_id=None
    )
    assert len(messages.items) == 2
    assert messages.items[-1]["source_ids"] == [result.body["id"]]


async def test_answer_must_match_a_pending_question_and_does_not_advance_generation(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    inputs = RunInputService(database)
    question_id = await inputs.request_question(
        active.id, 1, "Which scope?", UserInput.model_json_schema(), "clarification"
    )
    current = await runs.get(active.id)
    request = RunInputCreate(
        kind="answer", question_id=question_id, input=user_input("The API."), expected_generation=1
    )
    result = await inputs.submit(active.id, request, current.version, "answer")
    assert_design_schema("RunInput", result.body)
    current = await runs.get(active.id)
    with pytest.raises(ServiceError) as error:
        await inputs.submit(active.id, request, current.version, "another-answer")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    boundary = await inputs.boundary(active.id, 1)
    assert boundary.run.generation == 1
    assert boundary.applied_inputs[0].kind == "answer"


async def test_stale_version_and_generation_cannot_submit_input(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    inputs = RunInputService(database)
    with pytest.raises(ServiceError) as version:
        await inputs.submit(
            active.id,
            RunInputCreate(kind="steer", input=user_input(), expected_generation=1),
            1,
            "stale-version",
        )
    assert version.value.code == ErrorCode.VERSION_CONFLICT
    with pytest.raises(ServiceError) as generation:
        await inputs.submit(
            active.id,
            RunInputCreate(kind="steer", input=user_input(), expected_generation=2),
            active.version,
            "stale-generation",
        )
    assert generation.value.code == ErrorCode.RUN_GENERATION_CONFLICT


async def test_waiting_runs_keep_the_slot_and_interrupted_workers_require_reconciliation(
    database, runs
):
    first_session = await session(database, "waiting")
    other_session = await session(database, "running")
    await enqueue(runs, first_session, "waiting")
    waiting = await runs.claim("old-owner")
    await runs.set_waiting(waiting.id, 1, "waiting_approval", "Pending approval.")
    await enqueue(runs, first_session, "queued")
    await enqueue(runs, other_session, "running")
    interrupted = await runs.claim("old-owner")
    recovered = await runs.recover_interrupted()
    assert [run.id for run in recovered] == [interrupted.id]
    assert recovered[0].status == "recovery_required"
    assert (await runs.get(waiting.id)).status == "waiting_approval"
    assert await runs.claim("new-owner") is None


async def test_unclaimed_cancel_does_not_take_another_runs_session_slot(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id, "active")
    active = await runs.claim("owner")
    queued = await enqueue(runs, session_id, "cancelled")
    run = await runs.get(queued.body["run_id"])
    await runs.cancel(run.id, RunCancel(expected_version=1, expected_generation=1), 1, "cancel")
    await runs.finish(run.id, 1, "cancelled")
    assert (await ResourceService(database).get_session(session_id)).active_run_id == active.id
    async with database.engine.connect() as connection:
        owners = (
            (
                await connection.execute(
                    select(tables.runs.c.id).where(tables.runs.c.slot_session_id == session_id)
                )
            )
            .scalars()
            .all()
        )
        assert owners == [active.id]


async def test_persistent_queue_can_be_claimed_after_restart(tmp_path: Path):
    settings = AppSettings(data_dir=tmp_path)
    old = Connections(settings)
    await old.open()
    old_runs = RunService(old.business, settings)
    session_id = await session(old.business)
    accepted = await enqueue(old_runs, session_id)
    await old.close()
    current = Connections(settings)
    await current.open()
    try:
        claimed = await RunService(current.business, settings).claim("new-owner")
        assert claimed.id == accepted.body["run_id"]
        assert claimed.status == "running"
    finally:
        await current.close()


async def test_cancelled_run_rejects_unapplied_inputs_and_clears_pending_ids(database, runs):
    session_id = await session(database)
    await enqueue(runs, session_id)
    run = await runs.claim("worker")
    inputs = RunInputService(database)
    pending = await inputs.submit(
        run.id,
        RunInputCreate(kind="steer", input=user_input(), expected_generation=1),
        run.version,
        "steer",
    )
    current = await runs.get(run.id)
    await runs.cancel(
        run.id,
        RunCancel(expected_version=current.version, expected_generation=1),
        current.version,
        "cancel",
    )
    cancelled = await runs.finish(run.id, 1, "cancelled")
    assert not cancelled.pending_input_ids
    async with database.engine.connect() as connection:
        stored = await connection.scalar(
            select(tables.run_inputs.c.snapshot_json).where(
                tables.run_inputs.c.id == pending.body["id"]
            )
        )
        assert stored["status"] == "rejected"
        assert stored["applied_generation"] is None


async def test_wall_clock_jump_does_not_consume_run_active_budget(database, runs, monkeypatch):
    session_id = await session(database)
    await enqueue(runs, session_id)
    active = await runs.claim("worker")
    jumped = utc_now() + timedelta(days=30)
    monkeypatch.setattr(
        "zeekagent.adapters.storage.internal.persistence.run_repository.utc_now", lambda: jumped
    )
    paused = await runs.set_waiting(active.id, 1, "paused", "Review the current plan.")
    assert paused.elapsed_ms < 10_000


async def test_session_turn_order_is_preserved_when_timestamps_move_backwards(
    database, runs, monkeypatch
):
    session_id = await session(database)
    first = await enqueue(runs, session_id, "first")
    earlier = utc_now() - timedelta(days=1)
    monkeypatch.setattr(
        "zeekagent.adapters.storage.internal.application.history.utc_now", lambda: earlier
    )
    await enqueue(runs, session_id, "later")
    claimed = await runs.claim("worker")
    assert claimed.id == first.body["run_id"]


async def test_active_time_samples_are_cumulative_and_exclude_waiting(database, runs):
    nanoseconds = [0]
    timed = RunService(database, runs.settings, clock_ns=lambda: nanoseconds[0])
    session_id = await session(database)
    await enqueue(timed, session_id)
    run = await timed.claim("worker")
    nanoseconds[0] = 12_500_000_000
    first = await timed.account_active_time(run.id, 1)
    assert first.elapsed_ms == 12_500
    assert (await timed.account_active_time(run.id, 1)).version == first.version
    nanoseconds[0] = 15_750_000_000
    paused = await timed.set_waiting(run.id, 1, "waiting_input", "Awaiting an answer.")
    assert paused.elapsed_ms == 15_750
    nanoseconds[0] = 1_000_000_000_000
    assert (await timed.account_active_time(run.id, 1)).elapsed_ms == 15_750


async def test_restart_does_not_treat_a_new_monotonic_epoch_as_run_time(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    old = Connections(settings)
    await old.open()
    now = [0]
    service = RunService(old.business, settings, clock_ns=lambda: now[0])
    session_id = await session(old.business)
    await enqueue(service, session_id)
    active = await service.claim("old-worker")
    now[0] = 2_500_000_000
    await service.account_active_time(active.id, 1)
    await old.close()
    current = Connections(settings)
    await current.open()
    try:
        recovered = await RunService(
            current.business, settings, clock_ns=lambda: 999_000_000_000
        ).recover_interrupted()
        assert recovered[0].status == "recovery_required"
        assert recovered[0].elapsed_ms == 2_500
    finally:
        await current.close()
