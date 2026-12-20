"""Exercise the release decision on drained samples from the native replay format."""

import json

import pytest

from tooling.assess_hyperagent_replay import assess_replay

MIB = 1024**2


def journal(path, *, private_delta=0, handle_delta=0, end=True, adjust=None):
    rows = [{"event": "start", "profile": "24h", "monotonic_s": 0}]
    for board in range(1, 289):
        second = board * 300
        rows.append({"event": "board", "cycle": board - 1, "monotonic_s": second - 1})
        # A one-time allocation near hour 19 remains allocated through the end.
        service = 160 * MIB if second >= 19 * 3600 else 112 * MIB
        measurement = {
            "event": "memory",
            "monotonic_s": second,
            "boards": board,
            "service": {"Id": 12, "PrivateMemorySize64": service, "HandleCount": 70},
            "browser_host": {
                "Id": 18,
                "PrivateMemorySize64": 80 * MIB + board * private_delta,
                "HandleCount": 150 + board * handle_delta,
            },
        }
        if adjust:
            adjust(measurement)
        rows.append(measurement)
    if end:
        rows.append({"event": "complete", "monotonic_s": 86401, "seconds": 86401, "boards": 288})
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def test_completed_boards_cannot_pass_with_a_growing_browser(tmp_path):
    result = assess_replay(journal(tmp_path / "replay.jsonl", private_delta=MIB // 4))
    assert result["status"] == "growing"
    assert result["workload_complete"] and result["boards"] == 288
    browser = result["processes"]["browser_host"]
    assert browser["private_memory"]["per_100_runs"] == 2.5
    assert browser["private_memory"]["trend"] == "growing"
    assert result["processes"]["service"]["private_memory"]["trend"] == "level_or_falling"


def test_plateau_after_one_time_allocation_can_qualify(tmp_path):
    result = assess_replay(journal(tmp_path / "replay.jsonl"))
    assert result["status"] == "passed"
    service = result["processes"]["service"]
    assert service["pid"] == 12 and len(service["private_memory"]["hourly_medians"]) == 6
    assert service["private_memory"]["hourly_medians"][-3:] == [160] * 3


def test_growing_handles_need_review_even_when_private_memory_levels_out(tmp_path):
    result = assess_replay(journal(tmp_path / "replay.jsonl", handle_delta=1))
    assert result["status"] == "review"
    browser = result["processes"]["browser_host"]
    assert browser["handles"]["trend"] == "growing"
    assert browser["private_memory"]["trend"] == "level_or_falling"


def test_a_late_step_without_a_clear_trend_needs_review(tmp_path):
    def step(row):
        if row["boards"] > 276:
            row["service"]["PrivateMemorySize64"] += 48 * MIB

    result = assess_replay(journal(tmp_path / "replay.jsonl", adjust=step))
    assert result["status"] == "review"
    assert result["processes"]["service"]["private_memory"]["trend"] == "inconclusive"


@pytest.mark.parametrize("profile,boards", [("smoke", 2), ("burst", 40)])
def test_short_replays_report_finished_boards_without_resource_qualification(
    tmp_path, profile, boards
):
    path = tmp_path / "sample.jsonl"
    rows = [{"event": "start", "monotonic_s": 1, "profile": profile}]
    rows.extend({"event": "board", "cycle": i, "monotonic_s": 15 * (i + 1)} for i in range(boards))
    rows.append(
        {
            "event": "complete",
            "boards": boards,
            "seconds": 15 * boards,
            "monotonic_s": 15 * boards + 1,
        }
    )
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = assess_replay(path)
    assert result["status"] == "not_applicable" and result["workload_complete"]
    assert result["boards"] == boards and not result["processes"]


def test_live_journal_and_unfinished_write_cannot_issue_release_verdict(tmp_path):
    path = journal(tmp_path / "replay.jsonl", private_delta=MIB, end=False)
    with path.open("a", encoding="utf-8") as stream:
        stream.write('{"event": "complete", "monotonic_s":')
    result = assess_replay(path)
    assert result["status"] == "pending" and not result["workload_complete"]
    assert result["processes"]["browser_host"]["private_memory"]["trend"] == "growing"


@pytest.mark.parametrize("gap", ["different-process", "missing-samples", "short-workload"])
def test_discontinuous_or_short_evidence_cannot_qualify(tmp_path, gap):
    path = journal(tmp_path / "replay.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if gap == "different-process":
        for row in rows:
            if row["event"] == "memory" and row["boards"] >= 273:
                row["browser_host"]["Id"] = 22
    elif gap == "missing-samples":
        rows = [r for r in rows if r["event"] != "memory" or r["boards"] not in range(251, 258)]
    else:
        rows[0]["monotonic_s"] = 200
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = assess_replay(path)
    assert result["status"] == "review" and result["reason"]


@pytest.mark.parametrize("evidence", ["growing", "missing", "wrong-owner", "stable"])
def test_tree_qualified_replays_include_all_browser_processes_in_the_release_decision(
    tmp_path, evidence
):
    path = journal(tmp_path / "replay.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]["resource_scope"] = "browser_job_tree"
    for row in rows:
        if row["event"] != "memory" or (evidence == "missing" and row["boards"] == 275):
            continue
        row["browser_tree"] = {
            "Id": 19 if evidence == "wrong-owner" else 18,
            "PrivateMemorySize64": (200 + (row["boards"] if evidence == "growing" else 0)) * MIB,
            "HandleCount": 320,
            "ProcessCount": 3,
        }
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = assess_replay(path)
    assert result["status"] == {"stable": "passed", "growing": "growing"}.get(evidence, "review")
    if evidence in {"stable", "growing"}:
        metrics = result["processes"]["browser_tree"]
        assert metrics["private_memory"]["per_100_runs"] == (10 if evidence == "growing" else 0)


@pytest.mark.parametrize(
    ("evidence", "decision"),
    [("reserve", "passed"), ("allocated", "review"), ("wrong-owner", "review")],
)
def test_tail_reports_native_allocations_independently_of_heap_commitment(
    tmp_path, evidence, decision
):
    path = journal(tmp_path / "heap.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0]["service_heap_sampling"] = True
    for row in rows:
        if row["event"] != "memory":
            continue
        growth = row["boards"] * MIB // 4
        row["service_heap"] = {
            "Id": 99 if evidence == "wrong-owner" and row["boards"] > 275 else 12,
            "HeapCount": 5,
            "AllocatedBytes": 20 * MIB + (growth if evidence == "allocated" else 0),
            "CommittedBytes": 25 * MIB + growth,
            "PythonAllocatedBlocks": 900_000,
        }
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    result = assess_replay(path)
    assert result["status"] == decision
    if evidence == "wrong-owner":
        assert "heap" in result["reason"]
    else:
        native = result["processes"]["service"]["native_heap"]
        assert native["committed"]["trend"] == "growing"
        assert native["allocated"]["trend"] == (
            "growing" if evidence == "allocated" else "level_or_falling"
        )
        assert result["processes"]["service"]["private_memory"]["trend"] == "level_or_falling"
