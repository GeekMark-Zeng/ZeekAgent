"""Preparation telemetry measures overlapping work without double-counting elapsed time."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from zeekagent.modules.agent.internal.runtime.startup_timings import StartupTimings


def test_overlapping_steps_are_not_added_to_startup_wall_time():
    now = [0.0]
    created = datetime(2026, 10, 31, tzinfo=UTC)
    run = SimpleNamespace(
        generation=1, phases=[], created_at=created, updated_at=created + timedelta(seconds=3)
    )
    timings = StartupTimings(
        run, clock=lambda: now[0], utc_now=lambda: created + timedelta(seconds=3)
    )
    with timings.step("primary_model_open"):
        now[0] = 2
        with timings.step("intent_preparation"):
            now[0] = 5
        now[0] = 8
    now[0] = 10
    result = timings.finish()
    now[0] = 50

    assert result["created_to_iteration_ms"] == 3000
    assert result["wall_ms"] == result["measured_ms"] + result["unattributed_ms"] == 10000
    assert result["overlap_ms"] == 3000
    assert timings.snapshot() == result


def test_failed_step_records_failure_without_replacing_the_original_error():
    now = [0.0]
    run = SimpleNamespace(generation=2)
    timings = StartupTimings(run, clock=lambda: now[0])
    with pytest.raises(ValueError, match="Preparation failed"):
        with timings.step("file_capabilities"):
            now[0] = 2
            raise ValueError("Preparation failed")

    result = timings.finish()
    assert result["created_to_iteration_ms"] is None
    assert result["steps"] == [
        {"name": "file_capabilities", "offset_ms": 0.0, "duration_ms": 2000.0, "status": "failed"}
    ]
