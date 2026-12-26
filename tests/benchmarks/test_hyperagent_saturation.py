"""Opt-in saturation gate for cross-workspace execution in a dedicated service process."""

import asyncio
import gc
import json
import os
import secrets
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from time import perf_counter, process_time
from unittest.mock import patch
from weakref import WeakKeyDictionary

import pytest

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.api.test_hyperagent_capacity import capacity
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, task_rows
from tests.api.test_hyperagent_objectives import ROOT
from tests.benchmarks.native_service import settled_tree_memory, tree_memory
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup
from tests.runtime.hyperagent_replay_workload import ReleaseReplay
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_hyperagent_event_replay import submit
from zeekagent.service.api.app import prepare_service_process

SLOTS = 24
MODEL_LIMIT = 10
PROJECTS = 14


class PairedRelease:
    def __init__(self, root):
        self.boards = {
            name: ReleaseReplay(root, count=PROJECTS, label=name) for name in ("Blue", "Green")
        }
        self.full = asyncio.Event()
        self.waiting = 0
        self.peak = 0
        self.reported = set()

    def plan(self, content):
        (board,) = [
            w for name, w in self.boards.items() if f"Check the {name} release page" in content
        ]
        return {
            "summary": "Assign local release checks",
            "proposals": board.plans,
            "dependencies": [],
            "source_assignments": board.owners,
        }

    async def respond(self, body):
        prompt = json.dumps(body["messages"])
        (name,) = [key for key in self.boards if f"Inspect {key} release batch" in prompt]
        board = self.boards[name]
        (index,) = [i for i, plan in enumerate(board.plans) if plan["outcome"] in prompt]
        if not board.steps[index]:
            # Hold the initial model wave until all execution seats are genuinely running.
            self.waiting += 1
            self.peak = max(self.peak, self.waiting)
            try:
                await self.full.wait()
                return await board.respond(body)
            finally:
                self.waiting -= 1
        key = (name, index)
        if board.steps[index] == 2 and key not in self.reported:
            available = {t.get("function", {}).get("name") for t in body.get("tools", [])}
            assert "report_to_coordinator" in available
            self.reported.add(key)
            action = "release note read." if index else "release page verified."
            result = {"kind": "result", "summary": f"{name} release {index:02d}: {action}"}
            return tool_stream([("report_to_coordinator", result)])
        return await board.respond(body)


def latency(values):
    ordered = sorted(values)
    return {
        "samples": len(values),
        "p50_ms": round(ordered[(50 * len(values) - 1) // 100], 2),
        "p95_ms": round(ordered[(95 * len(values) - 1) // 100], 2),
        "p99_ms": round(ordered[(99 * len(values) - 1) // 100], 2),
        "max_ms": round(max(values), 2),
    }


async def verify_board(db, client, identifier, board):
    endpoint = f"{ROOT}/objectives/{identifier}"
    state = (await client.get(endpoint, params={"plan_view": "summary"})).json()
    assert state["closure"] == "completed"
    assert state["completion"]["outcome_count"] == PROJECTS
    tasks = {row["workspace_name"]: row for row in await task_rows(client, identifier)}
    assert set(tasks) == {path.parent.name for path in board.paths}
    checks = (await client.get(endpoint + "/requirements")).json()["items"]
    assert {item["text"] for item in checks if item["state"] == "local_verified"} == set(
        board.quotes
    )
    reports = db.execute(
        "SELECT work_item_id, run_id, summary FROM zeek_hyper_workspace_reports "
        "WHERE kind='result' AND objective_id=?",
        (identifier,),
    ).fetchall()
    assert len(reports) == PROJECTS
    expected = set()
    for index, path in enumerate(board.paths):
        task_id = tasks[path.parent.name]["id"]
        detail = await client.get(f"{ROOT}/tasks/{task_id}")
        assert detail.status_code == 200
        row = detail.json()
        assert row["id"] == task_id
        label, number = path.parent.name.split("-")
        action = "release note read." if index else "release page verified."
        expected.add((row["id"], row["run_id"], f"{label} release {number}: {action}"))
    assert set(reports) == expected
    runs = {run for _, run, _ in reports}
    assert len(runs) == PROJECTS
    process = db.execute(
        "SELECT run_id, status FROM zeek_processes WHERE id=?", (board.browser_process,)
    ).fetchone()
    assert process[0] in runs and process[1] == "exited"
    assert (
        db.execute(
            "SELECT count(*) FROM zeek_hyper_notifications "
            "WHERE objective_id=? AND purpose='final'",
            (identifier,),
        ).fetchone()[0]
        == 1
    )
    return runs


def claim_latencies(db):
    rows = db.execute(
        "SELECT run_id, MIN(CASE WHEN type='run.created' THEN committed_at END), "
        "MIN(CASE WHEN type='run.status' AND json_extract(payload_json, '$.status')='running' "
        "THEN committed_at END) FROM zeek_events WHERE type IN ('run.created','run.status') "
        "AND run_id IS NOT NULL GROUP BY run_id"
    ).fetchall()
    assert len(rows) == 2 * PROJECTS
    return latency(
        [
            (datetime.fromisoformat(taken) - datetime.fromisoformat(created)).total_seconds() * 1000
            for _, created, taken in rows
        ]
    )


def memory():
    import win32api
    import win32process

    counters = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())
    return {
        k: round(counters[k] / 2**20, 2)
        for k in ("WorkingSetSize", "PeakWorkingSetSize", "PagefileUsage", "PeakPagefileUsage")
    }


async def exercise(root):
    secret = secrets.token_hex(32)
    data = root / "service"
    data.mkdir()
    pair = PairedRelease(root / "projects")
    with loopback_listener() as listener:
        async with (
            BrowserReplayGroup() as group,
            dispatch_service(
                data,
                [],
                capacity=SLOTS,
                planning_reply=pair.plan,
                main_reply=pair.respond,
                verification_requested=True,
                port=listener.getsockname()[1],
                browser_host_secret=secret,
            ) as (app, client, _, _, calls),
            paired_browser(
                app, root / "host", secret, listener, background=True, resource_group=group
            ),
        ):
            for board in pair.boards.values():
                await board.register(client)
                board.start(False)
            epoch = await allow_dispatch(client, SLOTS)
            assert (await capacity(client))["available"] == SLOTS
            with closing(sqlite3.connect((data / "zeek.db").as_uri() + "?mode=ro", uri=True)) as db:
                business = app.state.connections.business
                lock = business._write_lock
                acquire = lock.acquire
                release = lock.release
                waits = []
                holds = []
                acquired_at = None
                begin_write = business._begin_write
                notify = business._notify_committed
                started = WeakKeyDictionary()
                transactions = []

                async def timed_begin(connection):
                    await begin_write(connection)
                    started[connection] = perf_counter()

                def timed_notify(transaction):
                    tick = started.pop(transaction.connection, None)
                    if tick is not None:
                        transactions.append((perf_counter() - tick) * 1000)
                    notify(transaction)

                async def timed_acquire():
                    nonlocal acquired_at
                    tick = perf_counter()
                    acquired = await acquire()
                    acquired_at = perf_counter()
                    waits.append((acquired_at - tick) * 1000)
                    return acquired

                def timed_release():
                    nonlocal acquired_at
                    if acquired_at is not None:
                        holds.append((perf_counter() - acquired_at) * 1000)
                        acquired_at = None
                    release()

                start_memory = memory()
                cpu = process_time()
                with (
                    patch.object(lock, "acquire", timed_acquire),
                    patch.object(lock, "release", timed_release),
                    patch.object(business, "_begin_write", timed_begin),
                    patch.object(business, "_notify_committed", timed_notify),
                ):
                    async with tree_memory(os.getpid(), group) as peaks:
                        facts = await observe(pair, client, db, epoch)
                facts["service_and_browser_peak_mib"] = peaks
                facts["core_cpu_seconds"] = round(process_time() - cpu, 2)
                facts["writer_queue"] = latency(waits)
                # Includes checkout. A bulk operation can release this gate before WAL commit.
                facts["writer_gate_hold"] = latency(holds) | {"total_ms": round(sum(holds), 2)}
                # Successful business BEGIN IMMEDIATE to commit acknowledgement.
                # Independent checkpoint-saver transactions are not counted in this series.
                facts["business_transaction"] = latency(transactions) | {
                    "total_ms": round(sum(transactions), 2)
                }
                facts["claims"] = claim_latencies(db)
                facts["start_mib"] = start_memory
                facts["settled_mib"] = memory()
                facts["model_requests"] = len(calls)
                assert facts["model_requests"] == 142
                facts["live_mib"] = await settled_tree_memory(os.getpid(), group)
                assert len(calls) == 142
        cleanup = json.loads((root / "host" / "cleanup.json").read_text())
        assert not cleanup["remaining"] and cleanup["studioAlive"]
    facts["desktop"] = cleanup["metrics"]
    assert facts["desktop"]["samples"] > 0
    facts["released_mib"] = memory()
    facts["database_bytes"] = sum(
        file.stat().st_size for file in data.glob("zeek.db*") if file.is_file()
    )
    facts["runtime"] = str(sys.modules["zeekagent"].__file__)
    print(json.dumps(facts), flush=True)


async def observe(pair, client, db, epoch):
    start = perf_counter()
    requests, delays, pauses = [], [], []
    collecting = 0.0
    peak = 0

    def on_gc(phase, data):
        nonlocal collecting
        if phase == "start":
            collecting = perf_counter()
        elif data["generation"] == 2:
            pauses.append((perf_counter() - collecting) * 1000)

    async def monitor():
        while True:
            tick = perf_counter()
            await asyncio.sleep(0.02)
            delays.append(max(0, (perf_counter() - tick - 0.02) * 1000))

    watcher = asyncio.create_task(monitor())
    gc.callbacks.append(on_gc)
    try:
        async with asyncio.timeout(120):
            responses = await asyncio.gather(
                *(submit(client, board, epoch, i) for i, board in enumerate(pair.boards.values()))
            )
            assert all(response.status_code == 202 for response in responses)
            goals = [response.json()["objective_id"] for response in responses]
            assert len(set(goals)) == 2
            while True:
                tick = perf_counter()
                slots = await capacity(client)
                requests.append((perf_counter() - tick) * 1000)
                running = slots["managed_executing"]
                assert running + slots["managed_reserved"] <= SLOTS
                peak = max(peak, running)
                if running == SLOTS and pair.waiting == MODEL_LIMIT:
                    pair.full.set()
                failed = db.execute(
                    "SELECT count(*) FROM zeek_runs WHERE status IN ('failed', 'cancelled')"
                ).fetchone()[0]
                if failed:
                    raise AssertionError(
                        f"{failed} terminal run failures in the saturation workload"
                    )
                if (
                    db.execute(
                        "SELECT count(*) FROM zeek_hyper_objectives WHERE closure='completed'"
                    ).fetchone()[0]
                    == 2
                ):
                    break
                await asyncio.sleep(0.2)
        elapsed = perf_counter() - start
        assert peak == SLOTS and pair.peak == MODEL_LIMIT
        first, second = [
            await verify_board(db, client, goal, board)
            for goal, board in zip(goals, pair.boards.values(), strict=True)
        ]
        assert first.isdisjoint(second)
        assert dict(db.execute("SELECT status,count(*) FROM zeek_runs GROUP BY status")) == {
            "succeeded": PROJECTS * 2
        }
        assert (await capacity(client))["available"] == SLOTS
        return {
            "seconds": round(elapsed, 2),
            "verified": len(first | second),
            "peak_runs": peak,
            "peak_model": pair.peak,
            "capacity": latency(requests),
            "event_loop": latency(delays),
            "full_collections": latency(pauses) if pauses else None,
        }
    except (AssertionError, TimeoutError):
        # Emit counts only. Do not retain messages, workspaces, credentials or tool inputs.
        print(
            json.dumps(
                {
                    "peak_runs": peak,
                    "peak_model": pair.peak,
                    "steps": {name: dict(board.steps) for name, board in pair.boards.items()},
                    "runs": dict(
                        db.execute("SELECT status, COUNT(*) FROM zeek_runs GROUP BY status")
                    ),
                    "goals": dict(
                        db.execute(
                            "SELECT closure, COUNT(*) FROM zeek_hyper_objectives GROUP BY closure"
                        )
                    ),
                }
            ),
            flush=True,
        )
        raise
    finally:
        gc.callbacks.remove(on_gc)
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_SATURATION") != "1",
    reason="Opt-in full-capacity offline replay with a local Electron host",
)
def test_two_objectives_fill_all_slots_and_publish_only_their_own_results(tmp_path):
    subprocess.run(
        [
            sys.executable,
            "-X",
            "faulthandler",
            "-m",
            "tests.benchmarks.test_hyperagent_saturation",
            str(tmp_path),
        ],
        check=True,
        cwd=Path(__file__).resolve().parents[2],
        timeout=200,
    )


if __name__ == "__main__":
    prepare_service_process()
    asyncio.run(exercise(Path(sys.argv[1])))
