"""Measure overlapping work items from completed native main-agent invocations."""

from datetime import datetime, timedelta
from itertools import pairwise

from tests.compatibility.native_service import resource


def work_item_parallelism(client, objective, samples, *, scenario):
    """Exclude queue time and nested reviewers. Do not count a shared endpoint as overlap."""
    count = objective["work_item_count"]
    assert len(samples) == count and objective["closure"] == "completed"
    revision = objective["completion"]["input_revision"]
    assert revision == objective["input_revision"]
    inputs = {task["source_input_id"] for task, _, _ in samples}
    assert len(inputs) == 1 and all(inputs)
    for key in ("id", "workspace_id", "session_id", "development_id", "run_id"):
        owners = {task[key] for task, _, _ in samples}
        assert len(owners) == count and all(owners), key

    intervals = []
    for task, run, invocations in samples:
        assert task["objective_id"] == objective["id"] and task["input_revision"] == revision
        assert task["run_id"] == run["id"] and task["session_id"] == run["session_id"]
        assert task["development_id"] == run["development_id"]
        assert run["execution_limit"]["work_item_id"] == task["id"]
        assert task["execution"]["generation"] == run["generation"] == 1
        assert not run.get("retry_of_run_id")
        assert run["status"] == "succeeded" and not invocations.get("next_cursor")
        (main,) = [row for row in invocations["items"] if row["kind"] == "main_agent"]
        assert main["run_id"] == run["id"] and main["generation"] == run["generation"]
        assert main["status"] == "succeeded" and main["parent_id"] is None
        start, end = (datetime.fromisoformat(main[key]) for key in ("created_at", "updated_at"))
        assert start.utcoffset() is not None and end.utcoffset() is not None and start < end
        intervals.append((start, end))

    # Use half-open intervals and publish only relative times, in anonymous start order.
    origin = min(start for start, _ in intervals)
    unit = timedelta(microseconds=1)
    spans = sorted(((start - origin) // unit, (end - origin) // unit) for start, end in intervals)
    boundaries = sorted({stamp for span in spans for stamp in span})
    peak_items = []
    peak_interval = None
    for left, right in pairwise(boundaries):
        active = [n for n, (start, end) in enumerate(spans, 1) if start <= left < end]
        if len(active) > len(peak_items):
            peak_items = active
            peak_interval = (left, right)

    limits = resource(client, "/hyperagent")["capacity"]
    capacity = min(limits["managed_limit"], limits["service_limit"])
    evidence = {
        "scenario": scenario,
        "count": count,
        "capacity": capacity,
        "peak": len(peak_items),
        "peak_interval_us": peak_interval,
        "peak_items": peak_items,
        "intervals_us": spans,
    }
    assert 2 <= len(peak_items) <= capacity, evidence
    return {"work_item_parallelism": evidence}
