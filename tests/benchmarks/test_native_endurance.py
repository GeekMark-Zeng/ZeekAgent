"""Run the original ten-workspace browser, throttle and contention replay against Rust."""

import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import allow_dispatch, task_rows
from tests.api.test_hyperagent_objectives import ROOT
from tests.benchmarks.native_service import (
    initialize,
    required_memory,
    runtime_identity,
    sample,
    service,
)
from tests.benchmarks.test_native_saturation import Loopback, diagnose
from tests.compatibility.native_service import API, local_model
from tests.runtime.hyperagent_replay_workload import ReleaseReplay
from tests.runtime.test_hyperagent_event_replay import complete_board, submit

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_ENDURANCE") != "1" or sys.platform != "win32",
    reason="Runs a paired desktop and native service against loopback only.",
)


class Release(ReleaseReplay):
    def plan(self, _):
        return {
            "summary": "Assign local release checks",
            "proposals": self.plans,
            "dependencies": [],
            "source_assignments": self.owners,
        }


class Screenshots(Release):
    async def respond(self, body):
        if self.steps[0]:
            return await super().respond(body)
        from tests.runtime.test_file_tools import tool_stream

        self.steps[0] += 1
        return tool_stream(
            [
                (
                    "run_browser",
                    {
                        "entry_path": "index.html",
                        "input_paths": ["index.html"],
                        "calls": [
                            {"tool": "browser_click", "arguments": {"target": "#check"}},
                            {
                                "tool": "browser_verify_text_visible",
                                "arguments": {"text": "Release ready"},
                                "requirement": self.quotes[0],
                            },
                            {
                                "tool": "browser_take_screenshot",
                                "arguments": {"type": "png", "filename": "release.png"},
                            },
                        ],
                    },
                )
            ]
        )


async def verify_capture(root):
    board = Screenshots(root / "projects", count=1)
    profile = root / "service"
    with local_model(Loopback(board)) as (endpoint, calls):
        await asyncio.to_thread(initialize, profile, endpoint, 5)
        async with service(profile, root / "host") as (_, client, _group):
            await board.register(client)
            epoch = await allow_dispatch(client)
            goal = (await submit(client, board, epoch, 0)).raise_for_status().json()["objective_id"]
            async with asyncio.timeout(25):
                while True:
                    items = await task_rows(client, goal)
                    if items and items[0]["activity"] in {
                        "execution_finished",
                        "execution_failed",
                        "review_required",
                    }:
                        break
                    await asyncio.sleep(0.1)
            (summary,) = items
            detail = (await client.get(f"{ROOT}/tasks/{summary['id']}")).raise_for_status().json()
            assert_design_schema("HyperTaskDetail", detail)
            assert detail["closure"] == "completed", detail
            ref = detail["browser_report"]
            assert ref["process_id"] == board.browser_process
            url = f"{API}/processes/{board.browser_process}/browser-screenshots"
            query = dict(
                run_id=ref["run_id"],
                generation=ref["generation"],
                session_id=detail["session_id"],
                report_id=ref["report_artifact_id"],
            )
            listing = (await client.get(url, params=query)).raise_for_status()
            assert listing.headers["cache-control"] == "no-store"
            assert_design_schema("BrowserScreenshots", listing.json())
            (image,) = listing.json()["items"]
            report = (
                (await client.get(f"{API}/artifacts/{query['report_id']}/content"))
                .raise_for_status()
                .json()
            )
            step = report["steps"][image["step"]]
            assert step["tool"] == "browser_take_screenshot" and step["status"] == "success"
            assert image["artifact_id"] in {ref["artifact_id"] for ref in step["artifacts"]}
            assert image["media_type"] == "image/png"
            data = (
                (await client.get(f"{API}/artifacts/{image['artifact_id']}/content"))
                .raise_for_status()
                .content
            )
            assert (
                data.startswith(b"\x89PNG")
                and image["digest"] == "sha256:" + hashlib.sha256(data).hexdigest()
            )
            for key in query:
                wrong = {**query, key: 2 if key == "generation" else "unrelated"}
                assert (await client.get(url, params=wrong)).status_code == 404
        assert len(calls) == 5


def test_browser_images_are_bound_to_the_completed_report(tmp_path):
    asyncio.run(verify_capture(tmp_path))


def thread_count(pid):
    import ctypes as ct
    from ctypes import wintypes as wt

    class Entry(ct.Structure):
        _fields_ = [
            (name, wt.DWORD)
            for name in ("size", "usage", "id", "owner", "priority", "delta", "flags")
        ]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateToolhelp32Snapshot
    create.argtypes = [wt.DWORD, wt.DWORD]
    create.restype = wt.HANDLE
    for call in (kernel.Thread32First, kernel.Thread32Next):
        call.argtypes = [wt.HANDLE, ct.POINTER(Entry)]
        call.restype = wt.BOOL
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    snapshot = create(4, 0)
    if snapshot == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        count = 0
        item = Entry(size=ct.sizeof(Entry))
        have = kernel.Thread32First(snapshot, ct.byref(item))
        while have:
            count += int(item.owner == pid)
            item.size = ct.sizeof(Entry)
            have = kernel.Thread32Next(snapshot, ct.byref(item))
        assert count > 0 and ct.get_last_error() == 18
        return count
    finally:
        kernel.CloseHandle(snapshot)


def counters(proc):
    import ctypes

    import win32api
    import win32con
    import win32process

    events = sample(proc)
    handle = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION, False, proc.pid)
    try:
        count = ctypes.c_ulong()
        assert ctypes.windll.kernel32.GetProcessHandleCount(
            ctypes.c_void_p(int(handle)), ctypes.byref(count)
        )
        stats = win32process.GetProcessMemoryInfo(handle)
    finally:
        handle.Close()
    return {
        "memory": events["memory"],
        "writes": events["writes"]["writer_queue"],
        "process": required_memory(proc.pid),
        "handles": count.value,
        "threads": thread_count(proc.pid),
        "pool_kib": stats["QuotaPagedPoolUsage"] // 1024,
    }


async def verify_restart(client, board, epoch, cycle, previous, fixture):
    """Replay the original key after process restart without paying for new model work."""
    before = fixture.count
    retried = await submit(client, board, epoch, cycle)
    assert retried.status_code == 202 and retried.json()["objective_id"] == previous
    saved = await client.get(f"{ROOT}/objectives/{previous}")
    assert saved.raise_for_status().json()["closure"] == "completed"
    assert fixture.count == before, "Restart or idempotent replay issued a model request"


async def boards(root, rounds):
    profile = root / "service"
    board = Release(root / "projects")
    fixture = Loopback(board)
    path = profile / "native.sqlite3"
    expected = 0
    previous = None
    with local_model(fixture) as (endpoint, calls):
        await asyncio.to_thread(initialize, profile, endpoint, 5)
        for epoch_index in range(2 if rounds > 1 else 1):
            indices = (
                range(0, max(rounds // 2, 1)) if epoch_index == 0 else range(rounds // 2, rounds)
            )
            async with service(profile, root / f"host-{epoch_index}", observe=True) as (
                proc,
                client,
                _group,
            ):
                if epoch_index == 0:
                    await board.register(client)
                    epoch = await allow_dispatch(client)
                else:
                    assert previous is not None
                    await verify_restart(client, board, epoch, indices.start - 1, previous, fixture)
                    print(json.dumps({"restart": indices.start, "new_requests": 0}), flush=True)
                with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                    for cycle in indices:
                        assert not calls and fixture.count == expected
                        try:
                            previous = await complete_board(
                                profile, client, db, board, epoch, cycle, filename=path.name
                            )
                        except BaseException:
                            diagnose(db)
                            raise
                        # One plan, then scope, read, verification and final response
                        # for every task. Every third cycle adds a single HTTP 429.
                        requests = 1 + 4 * len(board.paths) + int(cycle % 3 == 1)
                        expected += requests
                        assert len(calls) == requests and fixture.count == expected
                        stats = {
                            "cycle": cycle,
                            "sample": counters(proc),
                            "requests": len(calls),
                        }
                        print(json.dumps(stats), flush=True)
                        calls.clear()
                    await asyncio.sleep(2)
                    assert not calls
                    print(json.dumps({"idle": epoch_index, "sample": counters(proc)}), flush=True)
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
                assert not db.execute("pragma foreign_key_check").fetchall()
                assert db.execute(
                    "select count(*) from zeek_runs where status='succeeded'"
                ).fetchone()[0] == 10 * (indices.stop)
            assert not calls and fixture.count == expected
    assert fixture.count == rounds * 41 + board.rate_limits


def test_service_restart_and_endurance(tmp_path):
    release = runtime_identity()
    asyncio.run(boards(tmp_path, 40))
    assert runtime_identity() == release
    print(json.dumps({"verified_runtime": release}), flush=True)
