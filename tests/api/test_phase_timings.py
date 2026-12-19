"""Persist phase timing as observation without changing execution or replay identity."""

from datetime import timedelta

import pytest
from sqlalchemy import update

from tests.api.test_events import app as app
from tests.api.test_execution import execution as execution
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts
from zeekagent.domain.events import EventDraft
from zeekagent.domain.runs import PhaseSummary, RunCancel
from zeekagent.domain.serialization import utc_now


@pytest.mark.parametrize("stopped_status", ["paused", "cancelled", "waiting_input"])
async def test_phase_duration_excludes_stopped_time_after_checkpoint_continuation(
    app, execution, monkeypatch, stopped_status
):
    run, original, invocation, _ = execution
    start = utc_now()
    now = start
    journal = ExecutionJournal(original.database, phase_clock=lambda: now)
    await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="started"))
    for offset, status in [(3, stopped_status), (10, "running")]:
        with monkeypatch.context() as clock:
            clock.setattr(
                "zeekagent.adapters.storage.internal.persistence.transactions.utc_now",
                lambda offset=offset: start + timedelta(seconds=offset),
            )
            async with journal.database.transaction() as transaction:
                await transaction.append_event(
                    EventDraft(
                        type="run.status",
                        run_id=run.id,
                        generation=1,
                        payload={"status": status},
                    )
                )
    await observed_attempt(
        journal, invocation, "before-stop", "model", start, start + timedelta(seconds=2)
    )
    await observed_attempt(
        journal,
        invocation,
        "after-resume",
        "model",
        start + timedelta(seconds=11),
        start + timedelta(seconds=13),
    )
    await observed_attempt(
        journal,
        invocation,
        "interrupted-tool",
        "tool",
        start + timedelta(seconds=1),
        start + timedelta(seconds=13),
    )
    now += timedelta(seconds=15)
    result = await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="completed"))
    timing = result.phases[-1].details["timing"]
    assert timing["wall_ms"] == 8000
    assert timing["span_ms"] == 15000
    assert timing["suspended_ms"] == 7000
    assert timing["model_ms"] == 4000
    assert timing["tool_ms"] == 5000
    assert timing["overlap_ms"] == 3000
    assert timing["unattributed_ms"] == 2000
    assert timing["model_calls"] == 2
    assert timing["tool_calls"] == 1


async def observed_attempt(journal, invocation, key, kind, start, end):
    attempt = await journal.begin_attempt(invocation.id, key, kind=kind)
    attempt = await journal.finish_attempt(attempt.id, "succeeded")
    observed = attempt.model_copy(update={"created_at": start, "updated_at": end})
    async with journal.database.transaction() as transaction:
        await transaction.connection.execute(
            update(attempts)
            .where(attempts.c.id == attempt.id)
            .values(
                created_at=start.isoformat(),
                updated_at=end.isoformat(),
                snapshot_json=observed.model_dump(mode="json"),
            )
        )


async def test_reentered_phase_excludes_work_between_its_completed_cycles(app, execution):
    run, original, invocation, _ = execution
    start = utc_now()
    now = start
    journal = ExecutionJournal(original.database, phase_clock=lambda: now)
    await journal.phase(run.id, 1, PhaseSummary(phase="context", status="started"))
    now += timedelta(seconds=1)
    await journal.phase(run.id, 1, PhaseSummary(phase="context", status="completed"))
    await observed_attempt(
        journal,
        invocation,
        "implementation-between-contexts",
        "model",
        start + timedelta(seconds=10),
        start + timedelta(seconds=90),
    )
    now = start + timedelta(seconds=100)
    await journal.phase(run.id, 1, PhaseSummary(phase="context", status="started"))
    now += timedelta(seconds=2)
    result = await journal.phase(run.id, 1, PhaseSummary(phase="context", status="completed"))
    timing = result.phases[-1].details["timing"]
    assert timing["wall_ms"] == 3000
    assert timing["model_calls"] == 0
    assert timing["model_ms"] == 0
    assert timing["started_at"] == start.isoformat()
    assert timing["cycle_count"] == 2


async def test_parallel_model_and_tool_intervals_are_not_added_as_sequential_work(app, execution):
    run, journal, invocation, _ = execution
    start = utc_now()
    now = start
    journal = ExecutionJournal(journal.database, phase_clock=lambda: now)
    await journal.phase(run.id, 1, PhaseSummary(phase="verify", status="started"))
    child = await journal.begin_invocation(
        run.id, 1, "parallel-child", kind="subagent", parent_id=invocation.id
    )
    await observed_attempt(
        journal, invocation, "model-a", "model", start, start + timedelta(seconds=4)
    )
    await observed_attempt(
        journal,
        child,
        "model-b",
        "model",
        start + timedelta(seconds=1),
        start + timedelta(seconds=5),
    )
    await observed_attempt(
        journal,
        invocation,
        "tool",
        "tool",
        start + timedelta(seconds=2),
        start + timedelta(seconds=6),
    )
    now += timedelta(seconds=10)
    result = await journal.phase(run.id, 1, PhaseSummary(phase="verify", status="completed"))
    timing = result.phases[-1].details["timing"]
    assert timing["wall_ms"] == 10000
    assert timing["model_ms"] == 5000
    assert timing["tool_ms"] == 4000
    assert timing["overlap_ms"] == 3000
    assert timing["unattributed_ms"] == 4000
    assert timing["model_calls"] == 2
    assert timing["tool_calls"] == 1


async def test_phase_recovery_preserves_original_start_and_duplicate_completion_is_idempotent(
    app, execution
):
    run, original, _, _ = execution
    start = utc_now()
    journal = ExecutionJournal(original.database, phase_clock=lambda: start)
    await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="started"))
    later = start + timedelta(seconds=8)
    restored = ExecutionJournal(original.database, phase_clock=lambda: later)
    await restored.phase(run.id, 1, PhaseSummary(phase="execute", status="started"))
    complete = PhaseSummary(phase="execute", status="completed", details={"delivery": "retained"})
    first = await restored.phase(run.id, 1, complete)
    last = ExecutionJournal(original.database, phase_clock=lambda: later + timedelta(seconds=40))
    duplicate = await last.phase(run.id, 1, complete)
    assert duplicate.version == first.version
    assert duplicate.phases[-1].details["timing"]["wall_ms"] == 8000
    assert duplicate.phases[-1].details["timing"]["started_at"] == start.isoformat()
    assert duplicate.phases[-1].details["delivery"] == "retained"


async def test_terminal_phase_without_observed_start_does_not_invent_a_duration(app, execution):
    run, journal, _, _ = execution
    result = await journal.phase(run.id, 1, PhaseSummary(phase="intent", status="skipped"))
    timing = result.phases[-1].details["timing"]
    assert timing["start_observed"] is False
    assert timing["wall_ms"] == 0
    assert timing["model_calls"] == 0


@pytest.mark.parametrize("resumed,heartbeat_only", [(True, False), (False, False), (False, True)])
async def test_checkpoint_completion_counts_work_only_after_an_observed_continuation(
    app, execution, monkeypatch, resumed, heartbeat_only
):
    run, original, invocation, _ = execution
    start = utc_now()
    now = start
    journal = ExecutionJournal(original.database, phase_clock=lambda: now)
    await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="started"))
    await observed_attempt(
        journal, invocation, "before-failure", "model", start, start + timedelta(seconds=2)
    )
    now = start + timedelta(seconds=3)
    await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="failed"))
    for offset, status in [(3, "failed"), (10, "running")]:
        if status == "failed" and heartbeat_only:
            continue
        if status == "running" and not (resumed or heartbeat_only):
            continue
        with monkeypatch.context() as clock:
            clock.setattr(
                "zeekagent.adapters.storage.internal.persistence.transactions.utc_now",
                lambda offset=offset: start + timedelta(seconds=offset),
            )
            async with journal.database.transaction() as transaction:
                await transaction.append_event(
                    EventDraft(
                        type="run.status",
                        run_id=run.id,
                        generation=1,
                        payload={"status": status},
                    )
                )
    await observed_attempt(
        journal,
        invocation,
        "after-checkpoint",
        "model",
        start + timedelta(seconds=11),
        start + timedelta(seconds=14),
    )
    now = start + timedelta(seconds=15)
    completed = await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="completed"))
    timing = completed.phases[-1].details["timing"]
    assert timing["wall_ms"] == (8000 if resumed else 3000)
    assert timing["model_ms"] == (5000 if resumed else 2000)
    assert timing["model_calls"] == (2 if resumed else 1)
    assert timing["cycle_count"] == (2 if resumed else 1)
    assert (
        timing["cycle_started_at"] == (start + timedelta(seconds=10 if resumed else 0)).isoformat()
    )
    now += timedelta(seconds=50)
    duplicate = await journal.phase(run.id, 1, PhaseSummary(phase="execute", status="completed"))
    assert duplicate.version == completed.version


@pytest.mark.parametrize("status", ["failed", "cancelled", "recovery_required"])
async def test_failed_run_closes_its_started_phase_with_the_real_reason_and_saved_details(
    app, execution, status
):
    run, original, _, _ = execution
    start = utc_now() - timedelta(seconds=8)
    journal = ExecutionJournal(original.database, phase_clock=lambda: start)
    await journal.phase(
        run.id, 1, PhaseSummary(phase="execute", status="started", details={"receipt": "retained"})
    )
    if status == "cancelled":
        current = await app.state.runs.get(run.id)
        await app.state.runs.cancel(
            run.id,
            RunCancel(expected_version=current.version, expected_generation=1),
            current.version,
            "cancel-phase-test",
        )
    result = await app.state.runs.finish(run.id, 1, status, "The interrupted step needs attention.")
    phase = result.phases[-1]
    assert phase.status == "failed"
    assert phase.reason == "The interrupted step needs attention."
    assert phase.details["receipt"] == "retained"
    assert phase.details["timing"]["wall_ms"] >= 8000
    assert phase.details["timing"]["finished_at"]
