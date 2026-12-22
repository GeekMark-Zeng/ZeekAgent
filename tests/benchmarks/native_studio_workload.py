"""Production Studio interaction benchmark on a synthetic loopback-only profile.

Run after desktop:pack with ZEEK_HYPER_STUDIO_LOAD=1 and an offline Cargo home:
python -m pytest -q -s tests/benchmarks/native_studio_workload.py
The profile contains no API key. The two unmodified application bundles must
match the packaged bytes. Input events are scoped to the owned Chromium window.
"""

import asyncio
import hashlib
import json
import math
import os
import re
import sys
import threading
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from statistics import median
from tempfile import mkdtemp
from time import monotonic
from urllib.parse import urlparse

import httpx
import pytest

from tests.benchmarks.native_service import runtime_identity
from tests.compatibility.native_service import ROOT as STUDIO
from tests.compatibility.native_service import local_model, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    objective,
    wait_plan,
)
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_STUDIO_LOAD") != "1",
    reason="Requires two locally built Windows Studio windows.",
)
HELPER = STUDIO / "tests/client/helpers/hyperagent-mixed-window.cjs"
ELECTRON = STUDIO / "node_modules/electron/dist/electron.exe"
RELEASES = STUDIO / ".dev/studio-client/releases"
RELEASE = Path(
    os.environ.get("ZEEK_STUDIO_RELEASE_ROOT", RELEASES / "electron/win-unpacked/resources")
).resolve()
BUILD = Path(os.environ.get("ZEEK_STUDIO_BUILD_ROOT", STUDIO)).resolve()


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def identity():
    assert RELEASE.is_relative_to(RELEASES.resolve()) and (RELEASE / "app.asar").is_file()
    result = runtime_identity(build=BUILD, release=RELEASE)
    for name in (
        "zeekagent-server.exe",
        "zeekagent-supervisor.exe",
        "zeekagent-browser-worker.exe",
        "zeekagent-monitor.exe",
        "studio-runtime.json",
    ):
        current = digest(STUDIO / "desktop-resources/core-runtime" / name)
        assert digest(RELEASE / "core-runtime" / name) == current
        result[name] = current
    result["app.asar"] = digest(RELEASE / "app.asar")
    return result


class Inspections:
    def __init__(self, root):
        self.rows = []
        self.refs = []
        self.calls = Counter()
        self.active = set()
        self.lock = threading.Lock()
        self.full = threading.Event()
        self.release = threading.Event()
        for i in range(20):
            folder = root / "projects" / f"Mixed load - task {i % 5 + 1}"
            self.rows.append(
                {"outcome": f"Ledger inspection {i:02d}", "workspace_reference": str(folder)}
            )
            self.refs.append(f'Read the release note for entry {i:02d} in "{folder}".')

    def model(self, data):
        if "Propose the outcomes" in str(data["messages"][0]):
            self.calls["plan"] += 1
            return response(
                json.dumps(
                    {
                        "summary": "Assign the twenty inspections",
                        "proposals": self.rows,
                        "dependencies": [],
                        "source_assignments": [
                            {"quote": quote, "owner_index": i, "participant_indices": [i]}
                            for i, quote in enumerate(self.refs)
                        ],
                    }
                )
            )
        if scope := _scope_request(data):
            self.calls["scope"] += 1
            return scope
        (number,) = set(re.findall(r"release note for entry (\d\d)", str(data["messages"])))
        index = int(number)
        tools = _tool_messages(data)
        with self.lock:
            self.calls[number] += 1
        if not tools:
            with self.lock:
                self.active.add(index)
                if len(self.active) == 5:
                    self.full.set()
            try:
                assert self.release.wait(90)
            finally:
                with self.lock:
                    self.active.remove(index)
            return response(tool="read_file", name="read", path="release.txt")
        assert tools[0]["text"].strip() == "Release note verified."
        if len(tools) == 1:
            (criterion,) = set(re.findall(r"criterion:[0-9a-f]{64}", str(data["messages"])))
            return response(
                tool="submit_verification",
                name="checked",
                observations=[
                    {
                        "criterion_id": criterion,
                        "finding": "Release note verified.",
                        "citations": [{"path": "release.txt", "quote": tools[0]["text"].strip()}],
                    }
                ],
            )
        return response("Release note verified.")


async def seed(root, url):
    target = urlparse(url)
    assert target.hostname == "127.0.0.1"
    process = await asyncio.create_subprocess_exec(
        "cargo",
        "test",
        "--manifest-path",
        str(BUILD / "Cargo.toml"),
        "--offline",
        "--locked",
        "-p",
        "zeekagent-storage",
        "--test",
        "studio_workload",
        "--",
        "--ignored",
        env={
            **os.environ,
            "ZEEK_STUDIO_WORKLOAD_ROOT": str(root),
            "ZEEK_STUDIO_WORKLOAD_PORT": str(target.port),
        },
        cwd=STUDIO,
    )
    assert await process.wait() == 0


async def marker(root, name, *groups):
    async with asyncio.timeout(60):
        while True:
            try:
                return json.loads((root / f"{name}.json").read_bytes())
            except (FileNotFoundError, PermissionError):
                pass
            for failure in root.glob("*-failure.json"):
                raise AssertionError(failure.read_text(encoding="utf8"))
            assert all(g.returncode is None for g in groups), name
            await asyncio.sleep(0.05)


@asynccontextmanager
async def window(root, role):
    env = {
        key: v
        for key, v in os.environ.items()
        if key.upper()
        in {
            "APPDATA",
            "COMSPEC",
            "HOMEDRIVE",
            "HOMEPATH",
            "LOCALAPPDATA",
            "PATH",
            "PATHEXT",
            "PROCESSOR_ARCHITECTURE",
            "PROGRAMDATA",
            "SYSTEMDRIVE",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "WINDIR",
            "USERNAME",
            "USERDOMAIN",
        }
    }
    profile = root / ("profile" if role == "history" else "board-profile")
    env.update(
        STUDIO_DEV_SERVER="0",
        STUDIO_PROFILE_DIR=str(profile),
        ZEEK_USER_HOME=str(root / "home"),
        STUDIO_LOAD_ROLE=role,
        STUDIO_LOAD_ROOT=str(root),
        STUDIO_LOAD_RESOURCES=str(RELEASE),
        STUDIO_LOAD_BACKGROUND="1",
    )
    async with BrowserReplayGroup() as group:
        group.launch([str(ELECTRON), str(HELPER)], env)
        try:
            ready = await marker(root, role + "-ready", group)
            assert ready["sandbox"] and ready["bundleFiles"] > 2
            assert ready["rendererNode"] == ["undefined", "undefined"]
            assert urlparse(ready["endpoint"]).hostname == "127.0.0.1"
            yield group, ready
        finally:
            (root / (role + "-quit.json")).write_text("{}")
            if group.returncode is None:
                try:
                    assert await asyncio.wait_for(group.wait(), 15) == 0
                except TimeoutError:
                    group.terminate()
                    await group.wait()
                    raise


def distribution(samples, key):
    values = sorted(s[key] for s in samples)
    return {
        "samples": len(values),
        "median": round(median(values), 2),
        "p95": round(values[math.ceil(0.95 * len(values)) - 1], 2),
        "max": round(values[-1], 2),
    }


async def clicks(root, model, client, history, first):
    original = await marker(root, "history-loaded", history)
    assert original["messages"] == 481 and original["first"] and original["last"], original
    assert original["diffRows"] == 80000 and all(p["rows"] for p in original["boundaries"])
    epoch = configure(client, enabled=True, dispatch_enabled=True, coordinator_model_ref=MODEL)
    target = objective(
        client,
        epoch,
        "\n".join(model.refs),
        execution_settings={
            "model_ref": MODEL,
            "permission_level": "workspace_readonly",
            "verification_strategy": "standard",
            "harness_mode": "standard",
        },
    )
    planned = wait_plan(client, target)
    assert planned["work_item_count"] == 20 and planned["unassigned_required"] == 0, planned.get(
        "planning"
    )
    assert await asyncio.to_thread(model.full.wait, 30), model.calls
    held = model.active.copy()
    assert len(held) == 5 and len({i % 5 for i in held}) == 5
    external = root / "board-profile"
    external.mkdir()
    (external / "connection.json").write_text(
        json.dumps({"mode": "external", "endpoint": first["endpoint"]})
    )
    async with window(root, "board") as (board, second):
        assert first["endpoint"].rstrip("/") == second["endpoint"].rstrip("/")
        rows = await marker(root, "board-loaded", board, history)
        assert set(rows["outcomes"]) == {r["outcome"] for r in model.rows}
        tasks_path = ROOT + "/tasks?objective_id=" + planned["id"]
        held_tasks = resource(client, tasks_path)["items"]
        assert len(held_tasks) == 20
        before = resource(client, ROOT)
        assert before["capacity"]["available"] == 0
        (root / "measure.json").write_text("{}")
        measured = await marker(root, "board-measured", board, history)
        concurrent = await marker(root, "history-measured", board, history)
        clock = await marker(root, "clock", board, history)
        assert len(clock["events"]) == 24 and len(clock["intervals"]) == 12
        taps = [
            event
            for sample in clock["events"]
            for event in sample["timings"]
            if event["type"] == "click"
        ]
        (root / "switch.json").write_text("{}")
        restored = await marker(root, "switched", history, board)
        assert restored["first"] and restored["last"] and restored["messages"] == 481
        assert model.active == held
        assert resource(client, ROOT)["database_epoch"] == epoch
        assert resource(client, tasks_path)["items"] == held_tasks
        assert concurrent["final"]["messages"] == 481
        assert {p["end"] for p in concurrent["scrolls"]} == {False, True}
        samples = measured["samples"]
        assert len(samples) == 24 and all(s["trusted"] for s in samples)
        assert {s["outcome"] for s in samples} == set(rows["outcomes"])
        released = monotonic()
        model.release.set()
        async with asyncio.timeout(90):
            while (goal := resource(client, target))["closure"] != "completed":
                if any(
                    n["purpose"] == "blocked"
                    for n in resource(client, ROOT + "/notifications")["items"]
                ):
                    raise AssertionError("A read-only assignment did not complete.")
                await asyncio.sleep(0.15)
        elapsed = monotonic() - released
        assert goal["completion"]["outcome_count"] == 20
        tasks = resource(client, tasks_path)["items"]
        details = [resource(client, ROOT + "/tasks/" + task["id"]) for task in tasks]
        assert len({task["workspace_id"] for task in details}) == 5
        runs = {item["run_id"] for item in details}
        assert len(details) == len(runs) == 20
        for name in runs:
            run = resource(client, "/runs/" + name, FINAL)
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert run["status"] == "succeeded"
            report = next(
                p["details"]["reports"]["acceptance"]["report"]
                for p in run["phases"]
                if "reports" in p["details"]
            )
            assert report["status"] == "passed"
        assert resource(client, ROOT)["capacity"]["available"] == 5
        assert model.calls["plan"] == 1 and all(model.calls[f"{i:02d}"] == 3 for i in range(20))
        timings = {
            k: distribution(samples, k)
            for k in (
                "expandedMs",
                "detailMs",
                "serviceWaitMs",
                "renderWaitMs",
                "frameIntervalMs",
                "queueMs",
                "shellMs",
                "contentMs",
                "otherMs",
            )
        }
        return dict(
            messages=original["messages"],
            diffRows=original["diffRows"],
            concurrentScrolls=len(concurrent["scrolls"]),
            tasks=len(runs),
            workspaces=5,
            concurrent=5,
            releaseSeconds=round(elapsed, 3),
            httpRequests=sum(s["taskRequests"] for s in samples),
            electron=first["electron"],
            displayHz=second.get("refreshHz"),
            idleFrameMs=distribution([{"ms": t} for t in clock["intervals"]], "ms"),
            clickToPaintMs=distribution(taps, "duration") if taps else None,
            clickHandlingMs=distribution(taps, "processingMs") if taps else None,
            longFrames=sum(len(s["frames"]) for s in clock["events"]),
            **timings,
        )


async def test_two_studio_windows_share_one_native_service():
    assert BUILD == STUDIO or BUILD.is_relative_to(STUDIO / ".dev/rust")
    assert digest(BUILD / "adapters/storage/native/tests/studio_workload.rs") == digest(
        STUDIO / "adapters/storage/native/tests/studio_workload.rs"
    )
    build = identity()
    parent = BUILD / ".dev/studio-client/tmp"
    parent.mkdir(exist_ok=True, parents=True)
    root = Path(mkdtemp(prefix="native-mixed-", dir=parent))
    print(f"Isolated workload: {root}", flush=True)
    model = Inspections(root)
    with local_model(route(model.model)) as (endpoint, requests):
        await seed(root, endpoint)
        async with window(root, "history") as (history, first):
            try:
                with httpx.Client(base_url=first["endpoint"], trust_env=False, timeout=8) as client:
                    result = await clicks(root, model, client, history, first)
            finally:
                model.release.set()
    assert identity() == build
    entries = [
        json.loads(line)
        for line in (root / "profile/logs/studio-dev.log").read_bytes().splitlines()
        if line.strip()
    ]
    (ready,) = [line["fields"] for line in entries if line["event"] == "service_ready"]
    assert ready["service_pid"] > 0 and ready["pid"] > 0
    result.update(server=ready["service_pid"], supervisor=ready["pid"])
    print(json.dumps(result, sort_keys=True), flush=True)
    result.update(build=build, requests=len(requests))
    (root / "result.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    assert result["httpRequests"] > 0
    assert result["expandedMs"]["p95"] <= 60, result
    assert result["detailMs"]["p95"] <= 100, result
