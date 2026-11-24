"""Measure real Studio feedback with a long session, a large diff and twenty live work items."""

import asyncio
import json
import math
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import asynccontextmanager, closing
from pathlib import Path
from statistics import median
from tempfile import mkdtemp
from time import monotonic

import httpx
import pytest
from fastapi import FastAPI, Request, Response

from tests.api.hyperagent_paired_browser import REPOSITORY, browser_server, loopback_listener
from tests.api.test_hyperagent_capacity import capacity
from tests.api.test_hyperagent_dispatch import allow_dispatch, task_rows
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, write
from tests.integrations.test_models import chat_stream
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup
from tests.runtime.hyperagent_inventory_replay import inventory_configuration
from tests.runtime.hyperagent_packaged_inventory import (
    close_packaged_studio,
    status_events,
    studio_image,
)
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering

STUDIO = REPOSITORY / "StudioClient"
HELPERS = STUDIO / "tests/helpers"


class LedgerLoad:
    def __init__(self, root):
        self.plans = []
        self.quotes = []
        for i in range(20):
            project = root / "projects" / f"Mixed load - task {i % 5 + 1}"
            self.plans.append(
                {"outcome": f"Ledger inspection {i:02d}", "workspace_reference": str(project)}
            )
            self.quotes.append(f'Read the release note for entry {i:02d} in "{project}".')
        self.plans_requested = 0
        self.output_limits = Counter()
        self.calls = Counter()
        self.active = set()
        self.five_running = asyncio.Event()
        self.release = asyncio.Event()
        self.app = FastAPI()
        self.app.post("/v1/chat/completions")(self.reply)

    async def reply(self, request: Request):
        body = await request.json()
        self.output_limits[body.get("max_completion_tokens", body.get("max_tokens"))] += 1
        context = json.dumps(body["messages"])
        if "Propose the outcomes" in context:
            self.plans_requested += 1
            value = json_stream(
                {
                    "summary": "Assign the twenty inspections",
                    "proposals": self.plans,
                    "dependencies": [],
                    "source_assignments": [
                        {
                            "input_revision": 1,
                            "quote": q,
                            "owner_index": i,
                            "participant_indices": [i],
                        }
                        for i, q in enumerate(self.quotes)
                    ],
                }
            )
        elif "Classify the user's current goal" in context:
            result = decision("question")
            result["needs_verification"] = True
            if "Also interpret explicit task action constraints" not in context:
                result.pop("task_constraint")
            value = json_stream(with_steering(body, result))
        elif "Generate a concise conversation title" in context:
            value = json_stream({"title": "Read the release note"})
        elif "Summarize this conversation and extract durable preferences" in context:
            value = json_stream({"summary": "Read a release note.", "facts": []})
        else:
            (i,) = [i for i, plan in enumerate(self.plans) if plan["outcome"] in context]
            self.calls[i] += 1
            if self.calls[i] == 1:
                self.active.add(i)
                if len(self.active) == 5:
                    self.five_running.set()
                try:
                    await self.release.wait()
                finally:
                    self.active.remove(i)
                value = tool_stream([("read_file", {"path": "release.txt"})])
            elif self.calls[i] == 2:
                check = submission(paths=["release.txt"])
                check["report"]["acceptance_items"][0].update(
                    requirement=self.quotes[i], evidence_kind="inspection"
                )
                value = tool_stream([("submit_verification", check)])
            else:
                value = chat_stream()
        return Response(value, media_type="text/event-stream")


async def milestone(root, name, *groups):
    marker = root / f"{name}.json"
    async with asyncio.timeout(60):
        while True:
            try:
                return json.loads(marker.read_bytes())
            except FileNotFoundError:
                pass
            except PermissionError as exc:
                # A newly renamed receipt can be visible before Windows releases the sharing lock.
                code = getattr(exc, "winerror", None)
                if sys.platform != "win32" or code not in (None, 5, 32, 33):
                    raise
            for failure in root.glob("*-failure.json"):
                raise AssertionError(failure.read_text(encoding="utf-8"))
            assert all(group.returncode is None for group in groups), "Studio exited early"
            await asyncio.sleep(0.05)


@asynccontextmanager
async def window(root, role, profile, resources):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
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
    env.update(
        STUDIO_DEV_SERVER="0",
        STUDIO_PROFILE_DIR=str(profile),
        ZEEK_USER_HOME=str(root / "home"),
        STUDIO_LOAD_ROLE=role,
        STUDIO_LOAD_ROOT=str(root),
        STUDIO_LOAD_RESOURCES=str(resources),
    )
    async with BrowserReplayGroup() as group:
        group.launch(
            [
                str(STUDIO / "node_modules/electron/dist/electron.exe"),
                str(HELPERS / "hyperagent-mixed-window.cjs"),
            ],
            env,
        )
        try:
            ready = await milestone(root, role + "-ready", group)
            assert ready["rendererNode"] == ["undefined", "undefined"]
            assert ready["sandbox"] and ready["bundleFiles"] > 2
            yield group, ready
        finally:
            await close_packaged_studio(group)


def source_tree(directory):
    return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*.py")}


def coordination_snapshot(root, database):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        transitions = db.execute(
            "SELECT id, action, status FROM zeek_hyper_transitions ORDER BY id"
        ).fetchall()
    log = (root / "profile/logs/studio-dev.log").read_bytes().splitlines(keepends=True)
    ready = [
        json.loads(line) for line in log if line.endswith(b"\n") and b'"service_ready"' in line
    ]
    supervisors = [row["fields"]["pid"] for row in ready if row["event"] == "service_ready"]
    assert len(supervisors) == 1
    log = (root / "profile/logs/core-dev.log").read_bytes()
    servers = re.findall(rb"Started server process \[(\d+)\]", log)
    assert len(servers) == 1
    return {"transitions": transitions, "supervisor": supervisors[0], "server": int(servers[0])}


def distribution(samples, key):
    ordered = sorted(row[key] for row in samples)
    return {
        "samples": len(ordered),
        "median": median(ordered),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "max": ordered[-1],
    }


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_STUDIO_LOAD") != "1",
    reason="Opt-in mixed load with two real Windows Studio clients",
)
async def test_work_item_clicks_share_service_with_long_session_and_large_diff():
    image, identity = await asyncio.to_thread(studio_image, os.environ["ZEEK_HYPER_COMPARE_STUDIO"])
    resources = image.parent / "resources"
    package = Path("core-runtime/Lib/site-packages/zeekagent")
    assert source_tree(resources / package) == source_tree(STUDIO / "desktop-resources" / package)
    base = REPOSITORY / ".dev/studio-client/tmp"
    base.mkdir(parents=True, exist_ok=True)
    root = Path(mkdtemp(prefix="hyperagent-board-", dir=base))
    print(f"Mixed UI artifacts: {root}", flush=True)
    data = root / "profile/core-dev"
    model = LedgerLoad(root)
    with loopback_listener() as listener:
        endpoint = f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        seed = await asyncio.create_subprocess_exec(
            sys.executable,
            str(HELPERS / "mixed-load-seed.py"),
            str(root),
            endpoint,
            env={
                **os.environ,
                "ZEEK_USER_HOME": str(root / "home"),
                "STUDIO_MIXED_KEY": "local-fixture",
            },
        )
        assert await seed.wait() == 0
        for plan in model.plans[:5]:
            (Path(plan["workspace_reference"]) / "release.txt").write_text(
                "Release note verified.\n"
            )
        config = inventory_configuration(endpoint)
        config["settings"]["limits"] = {"concurrent_runs": 5, "concurrent_model_requests": 10}
        write(data, config)
        async with (
            browser_server(model.app, listener),
            window(root, "history", root / "profile", resources) as (history, first),
            httpx.AsyncClient(base_url=first["endpoint"], trust_env=False) as client,
            status_events(
                client, event_types={"hyper.objective.changed", "hyper.task.changed"}
            ) as changed,
        ):
            # Each original instruction must have a dispatch mandate when it is admitted.
            epoch = await allow_dispatch(client)
            goal = await accepted(client, epoch, "\n".join(model.quotes), "ledger-goal")
            async with asyncio.timeout(15):
                while True:
                    pulse = changed()
                    if len(await task_rows(client, goal)) == 20:
                        break
                    await pulse.wait()
            external = root / "board-profile"
            external.mkdir()
            (external / "connection.json").write_text(
                json.dumps({"mode": "external", "endpoint": first["endpoint"]})
            )
            async with window(root, "board", external, resources) as (board, second):
                assert first["endpoint"].rstrip("/") == second["endpoint"].rstrip("/")
                original = await milestone(root, "history-loaded", history)
                rows = await milestone(root, "board-loaded", board)
                assert set(rows["outcomes"]) == {p["outcome"] for p in model.plans}
                assert original["first"] and original["last"] and original["messages"] >= 480
                assert original["diffRows"] == 80000 and all(
                    page["rows"] for page in original["boundaries"]
                )
                try:
                    await asyncio.wait_for(model.five_running.wait(), 30)
                    active = model.active.copy()
                    before = coordination_snapshot(root, data / "zeek.db")
                    assert (await capacity(client))["available"] == 0
                    (root / "measure.json").write_text("{}")
                    measured = await milestone(root, "board-measured", board, history)
                    concurrent = await milestone(root, "history-measured", history)
                    (root / "switch.json").write_text("{}")
                    restored = await milestone(root, "switched", history, board)
                    after = coordination_snapshot(root, data / "zeek.db")
                    assert (
                        before == after
                        and (await client.get(ROOT)).json()["database_epoch"] == epoch
                    )
                    assert restored["first"] and restored["last"] and model.active == active
                finally:
                    released = monotonic()
                    model.release.set()
                samples = measured["samples"]
                assert len(samples) == 24 and all(s["trusted"] for s in samples)
                assert {s["outcome"] for s in samples} == set(rows["outcomes"])
                assert {p["end"] for p in concurrent["scrolls"]} == {False, True}
                assert concurrent["final"]["messages"] == original["messages"]
                async with asyncio.timeout(90):
                    while True:
                        pulse = changed()
                        objective = (await client.get(f"{ROOT}/objectives/{goal}")).json()
                        if objective["closure"] == "completed":
                            drain_seconds = monotonic() - released
                            break
                        await pulse.wait()
                final = await task_rows(client, goal)
                assert objective["completion"]["outcome_count"] == 20
                details = [(await client.get(f"{ROOT}/tasks/{r['id']}")).json() for r in final]
                run_ids = {row["run_id"] for row in details}
                assert len(details) == len(run_ids) == 20 and None not in run_ids
                runs = await asyncio.gather(
                    *(client.get(f"/api/v1/runs/{run_id}") for run_id in run_ids)
                )
                assert all(response.json()["status"] == "succeeded" for response in runs)
                for response in runs:
                    verify = next(
                        phase for phase in response.json()["phases"] if phase["phase"] == "verify"
                    )
                    assert (
                        verify["details"]["reports"]["acceptance"]["report"]["status"] == "passed"
                    )
                assert all(
                    response.json()["execution_limit"]["permission_level"] == "workspace_readonly"
                    for response in runs
                )
                assert len({r["workspace_id"] for r in details}) == 5
                assert (await capacity(client))["available"] == 5 and model.plans_requested == 1
                assert set(model.output_limits) == {128000}
                result = {
                    "build": identity,
                    "history": first,
                    "board": second,
                    "epoch": epoch,
                    "goal": goal,
                    "work_items": len(final),
                    "workspaces": 5,
                    "concurrent_runs": 5,
                    "history_messages": original["messages"],
                    "diff_rows": original["diffRows"],
                    "concurrent_diff_scrolls": len(concurrent["scrolls"]),
                    "supervisor": after["supervisor"],
                    "server": after["server"],
                    "drain_seconds": round(drain_seconds, 3),
                    "requested_limits": model.output_limits,
                    "planning_calls": model.plans_requested,
                    "expanded_ms": distribution(samples, "expandedMs"),
                    "detail_ms": distribution(samples, "detailMs"),
                }
                (root / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                print(json.dumps(result, ensure_ascii=True), flush=True)
                assert result["expanded_ms"]["p95"] <= 200, result
