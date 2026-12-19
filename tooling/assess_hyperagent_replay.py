"""Assess drained memory samples in a native HyperAgent replay without changing its journal."""

import argparse
import json
from itertools import combinations, pairwise
from math import isfinite
from pathlib import Path
from statistics import median, quantiles

HALF_HOUR = 1800
TAIL_SECONDS = 12 * HALF_HOUR
RUNS_PER_BOARD = 10
MIB = 1024**2


def measured_trend(buckets, process, field, unit):
    values = [[row[process][field] / unit for row in bucket] for bucket in buckets]
    points = [
        (median(row["boards"] for row in bucket) * RUNS_PER_BOARD, median(group))
        for bucket, group in zip(buckets, values, strict=True)
    ]

    def slope(samples):
        return median(
            (y2 - y1) * 100 / (x2 - x1) for (x1, y1), (x2, y2) in combinations(samples, 2)
        )

    hours = [first + second for first, second in zip(values[::2], values[1::2], strict=True)]
    overall, recent = slope(points), slope(points[6:])
    last_low = quantiles(hours[-1], method="inclusive")[0]
    first_high, fourth_high = (quantiles(hours[i], method="inclusive")[2] for i in (0, 3))
    rises = [i for i, (a, b) in enumerate(pairwise(points[6:])) if b[1] > a[1]]
    repeated_rise = bool(rises) and rises[-1] - rises[0] >= 2
    if overall > 0 and recent > 0 and repeated_rise and last_low > max(first_high, fourth_high):
        trend = "growing"
    elif recent <= 0 and last_low <= fourth_high:
        trend = "level_or_falling"
    else:
        trend = "inconclusive"
    return {
        "trend": trend,
        "hourly_medians": [round(median(hour), 3) for hour in hours],
        "per_100_runs": round(overall, 4),
        "last_three_hours_per_100_runs": round(recent, 4),
    }


def inspect_tail(rows, drained, end, scope, *, sampled_heap=False):
    beginning = end - TAIL_SECONDS
    samples = [row for row in drained if beginning <= row["monotonic_s"] <= end]
    if any(
        row["event"] in {"host", "restart"} and beginning <= row["monotonic_s"] <= end
        for row in rows
    ):
        return {}, "A service restart or browser pairing splits the observation window."
    if not samples or any(
        right["boards"] != left["boards"] + 1 or right["monotonic_s"] <= left["monotonic_s"]
        for left, right in pairwise(samples)
    ):
        return {}, "The tail is missing consecutive drained boards."
    times = [beginning, *(row["monotonic_s"] for row in samples), end]
    # Two scheduled intervals plus the existing per-board execution deadline.
    if any(right - left > 2 * 300 + 120 for left, right in pairwise(times)):
        return {}, "The gap between drained samples is too long to assess the tail."
    buckets = [[] for _ in range(12)]
    for row in samples:
        index = min(11, int((row["monotonic_s"] - beginning) // HALF_HOUR))
        buckets[index].append(row)
    if any(len(bucket) < 3 for bucket in buckets):
        return {}, "Each half hour needs at least three drained measurements."

    names = ["service", "browser_host"]
    if scope == "browser_job_tree":
        for row in samples:
            tree = row.get("browser_tree") or {}
            host = row["browser_host"]
            if (
                tree.get("Id") != host["Id"]
                or type(tree.get("ProcessCount")) is not int
                or tree["ProcessCount"] < 1
                or any(
                    type(tree.get(field)) is not int or tree[field] < host[field]
                    for field in ("PrivateMemorySize64", "HandleCount")
                )
            ):
                return (
                    {},
                    "The browser process tree is incomplete or does not belong to its Studio.",
                )
        names.append("browser_tree")
    processes = {}
    for name in names:
        pids = {row[name]["Id"] for row in samples}
        if len(pids) != 1:
            return {}, f"The {name} process changed during the observation window."
        if any(
            not isinstance(row[name][field], int) or row[name][field] <= 0
            for row in samples
            for field in ("Id", "PrivateMemorySize64", "HandleCount")
        ):
            return {}, f"The {name} measurements are incomplete."
        processes[name] = {
            "pid": pids.pop(),
            "samples": len(samples),
            "private_memory": measured_trend(buckets, name, "PrivateMemorySize64", MIB),
            "handles": measured_trend(buckets, name, "HandleCount", 1),
        }
    if sampled_heap:
        for row in samples:
            heap = row.get("service_heap")
            if (
                not isinstance(heap, dict)
                or heap.get("Id") != processes["service"]["pid"]
                or any(
                    type(heap.get(field)) is not int or heap[field] <= 0
                    for field in (
                        "HeapCount",
                        "AllocatedBytes",
                        "CommittedBytes",
                        "PythonAllocatedBlocks",
                    )
                )
                or heap["CommittedBytes"] < heap["AllocatedBytes"]
            ):
                return processes, "Native heap samples are incomplete or from a different process."
        processes["service"]["native_heap"] = {
            "allocated": measured_trend(buckets, "service_heap", "AllocatedBytes", MIB),
            "committed": measured_trend(buckets, "service_heap", "CommittedBytes", MIB),
            "python_blocks": measured_trend(buckets, "service_heap", "PythonAllocatedBlocks", 1),
        }
    return processes, None


def assess_replay(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        # The writer appends one newline-terminated record after each observation.
        rows = [json.loads(line) for line in stream if line.endswith("\n")]
    starts = [row for row in rows if row["event"] == "start"]
    ends = [row for row in rows if row["event"] == "complete"]
    result = {"status": "pending", "workload_complete": False, "boards": 0, "processes": {}}
    if not starts:
        return {**result, "reason": "The workload has not started."}
    if len(starts) != 1 or len(ends) > 1:
        return {**result, "status": "review", "reason": "The journal contains multiple workloads."}
    scope = starts[0].get("resource_scope", "service_and_host")
    result["resource_scope"] = scope
    if scope not in {"service_and_host", "browser_job_tree"}:
        return {**result, "status": "review", "reason": "Unrecognized browser resource scope."}
    cycles = [row["cycle"] for row in rows if row["event"] == "board"]
    if starts[0]["profile"] != "24h":
        result.update(
            status="not_applicable",
            reason="This is not a 24-hour replay.",
            boards=len(cycles),
            workload_complete=bool(ends) and ends[0]["boards"] == len(cycles),
        )
        return result
    drained = [row for row in rows if row["event"] == "memory"]
    if not drained:
        return {
            **result,
            "status": "review" if ends else "pending",
            "reason": "There are no drained measurements.",
        }
    end = ends[0]["monotonic_s"] if ends else drained[-1]["monotonic_s"]
    elapsed = end - starts[0]["monotonic_s"]
    result.update(boards=drained[-1]["boards"], elapsed_hours=round(elapsed / 3600, 3))
    if ends:
        count = result["boards"]
        if not (
            isfinite(elapsed)
            and elapsed >= 24 * 3600
            and ends[0]["seconds"] >= 24 * 3600
            and drained[-1]["monotonic_s"] <= end
            and ends[0]["boards"] == count
            and count >= 240
            and len(cycles) == count
            and all(cycle == index for index, cycle in enumerate(cycles))
        ):
            return {**result, "status": "review", "reason": "Workload duration or counts disagree."}
        result["workload_complete"] = True
    processes, reason = inspect_tail(
        rows, drained, end, scope, sampled_heap=starts[0].get("service_heap_sampling") is True
    )
    result["processes"] = processes
    if not ends:
        return {**result, "reason": reason or "Interim measurements; the workload is still open."}
    if reason:
        return {**result, "status": "review", "reason": reason}
    if any(process["private_memory"]["trend"] == "growing" for process in processes.values()):
        return {**result, "status": "growing", "reason": "Private memory continues to increase."}
    native_heap = processes["service"].get("native_heap")
    if native_heap and any(
        native_heap[field]["trend"] != "level_or_falling"
        for field in ("allocated", "python_blocks")
    ):
        return {**result, "status": "review", "reason": "Live allocation trends need review."}
    if any(
        process[metric]["trend"] != "level_or_falling"
        for process in processes.values()
        for metric in ("private_memory", "handles")
    ):
        return {**result, "status": "review", "reason": "The resource trend needs review."}
    return {**result, "status": "passed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    try:
        result = assess_replay(args.journal)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(f"Cannot assess the replay journal: {error}")
    print(json.dumps(result, indent=2))
    return {"passed": 0, "growing": 1}.get(result["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
