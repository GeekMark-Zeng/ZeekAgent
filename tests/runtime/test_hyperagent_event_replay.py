"""Opt-in wall-clock replay of native dispatch, browser receipts and recovery under pressure."""

import asyncio
import gc
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import pytest

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.api.test_hyperagent_capacity import capacity
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, task_rows
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup
from tests.runtime.hyperagent_native_heap import NativeHeapProbe
from tests.runtime.hyperagent_replay_workload import ReleaseReplay
from tooling.assess_hyperagent_replay import assess_replay


def sample(root, event, **values):
    row = dict(event=event, monotonic_s=round(monotonic(), 3), **values)
    with (root / "replay.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row) + "\n")
    print(json.dumps(row), flush=True)


async def submit(client, replay, epoch, cycle):
    return await client.post(
        ROOT + "/objectives",
        headers=key(f"board-{cycle}"),
        json={
            "database_epoch": epoch,
            "text": "\n".join(replay.quotes),
            "execution_settings": {"permission_level": "workspace_full"},
        },
    )


async def control(client, endpoint, epoch, cycle, action):
    started = monotonic()
    attempt = 0
    while True:
        view = await client.get(endpoint, params={"plan_view": "summary"})
        response = await client.post(
            endpoint + "/" + action,
            params={"plan_view": "summary"},
            headers={**key(f"{action}-{cycle}-{attempt}"), "If-Match": view.headers["etag"]},
            json={"database_epoch": epoch},
        )
        if response.status_code != 412:
            assert response.status_code == 202, response.text
            return round((monotonic() - started) * 1000, 1)
        attempt += 1


async def complete_board(root, client, db, replay, epoch, cycle, *, filename="zeek.db"):
    replay.start(rate_limit=(cycle % 3 == 1))
    requests_before = replay.rate_limits
    started = monotonic()
    # An independent SQLite writer delays this acceptance in the same way as a busy local store.
    if cycle % 3 == 1:
        with closing(
            sqlite3.connect(root / filename, timeout=3, check_same_thread=False)
        ) as writer:
            await asyncio.to_thread(writer.execute, "BEGIN IMMEDIATE")
            pending = asyncio.create_task(submit(client, replay, epoch, cycle))
            try:
                await asyncio.sleep(0.4)
                assert not pending.done(), (
                    "A writer accepted an objective before the store was released"
                )
            finally:
                writer.rollback()
            created = await pending
    else:
        created = await submit(client, replay, epoch, cycle)
    accepted_ms = (monotonic() - started) * 1000
    assert created.status_code == 202, created.text
    duplicate = await submit(client, replay, epoch, cycle)
    assert duplicate.status_code == 202 and duplicate.json() == created.json()
    goal = created.json()["objective_id"]
    endpoint = f"{ROOT}/objectives/{goal}"
    high = 0
    controls = []
    checked_controls = False
    async with asyncio.timeout(120):
        while True:
            state = (await client.get(endpoint, params={"plan_view": "summary"})).json()
            slots = await capacity(client)
            active = slots["managed_executing"] + slots["managed_reserved"]
            assert active <= 5, slots
            high = max(active, high)
            if high >= 2 and not checked_controls:
                checked_controls = True
                for action in ("pause", "resume"):
                    controls.append(await control(client, endpoint, epoch, cycle, action))
            if state["closure"] == "completed":
                break
            rows = await task_rows(client, goal)
            assert not any(row["activity"] in {"failed", "review_required"} for row in rows), rows
            await asyncio.sleep(0.2)
    assert checked_controls and state["completion"]["outcome_count"] == 10
    summaries = await task_rows(client, goal)
    details = await asyncio.gather(*(client.get(f"{ROOT}/tasks/{row['id']}") for row in summaries))
    run_ids = {reply.json()["run_id"] for reply in details}
    assert len(summaries) == len(run_ids) == 10 and None not in run_ids
    requirements = (await client.get(endpoint + "/requirements")).json()["items"]
    assert {row["text"] for row in requirements if row["state"] == "local_verified"} == set(
        replay.quotes
    )
    assert (await capacity(client))["available"] == 5
    assert replay.rate_limits - requests_before == int(cycle % 3 == 1)
    assert replay.browser_process
    effect = db.execute(
        "SELECT run_id, status FROM zeek_processes WHERE id=?", (replay.browser_process,)
    ).fetchone()
    assert effect[0] in run_ids and effect[1] == "exited"
    assert db.execute("SELECT count(*) FROM zeek_runs").fetchone()[0] == 10 * (cycle + 1)
    assert (
        db.execute(
            "SELECT count(*) FROM zeek_processes WHERE run_id=? AND id!=?",
            (effect[0], replay.browser_process),
        ).fetchone()[0]
        == 0
    )
    assert (
        db.execute(
            "SELECT count(*) FROM zeek_hyper_notifications "
            "WHERE objective_id=? AND purpose='final'",
            (goal,),
        ).fetchone()[0]
        == 1
    )
    sample(
        root,
        "board",
        cycle=cycle,
        seconds=round(monotonic() - started, 2),
        peak_seats=high,
        peak_first_model_requests=replay.peak,
        accept_ms=round(accepted_ms, 1),
        control_ms=controls,
        rate_limits=replay.rate_limits - requests_before,
        events=db.execute("SELECT max(sequence) FROM zeek_events").fetchone()[0],
        db_bytes=(root / filename).stat().st_size,
        wal_bytes=sum(path.stat().st_size for path in root.glob(filename + "-wal")),
    )
    return goal


async def observe_idle(root, calls, seconds):
    before = len(calls)
    started = monotonic()
    while remaining := max(0, seconds - (monotonic() - started)):
        await asyncio.sleep(min(60, remaining))
        assert len(calls) == before
        sample(
            root,
            "idle",
            seconds=round(monotonic() - started, 2),
            new_model_requests=len(calls) - before,
        )


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_REPLAY") not in {"smoke", "burst", "24h"},
    reason="Explicit native Electron and SQLite endurance replay",
)
async def test_wall_clock_replay_converges_across_storage_provider_and_browser_delays(tmp_path):
    profile = os.environ["ZEEK_HYPER_REPLAY"]
    long = profile == "24h"
    boards_per_phase = 20 if profile == "burst" else 1
    heap = NativeHeapProbe() if os.environ.get("ZEEK_HYPER_NATIVE_HEAP") == "1" else None
    started = monotonic()
    cycle = 0
    last = None
    host_bundle = tmp_path / "browser-0" / "browser.cjs"
    host_digest = None
    first_capability = None
    sample(
        tmp_path,
        "start",
        pid=os.getpid(),
        profile=profile,
        resource_scope="browser_job_tree",
        service_heap_sampling=heap is not None,
    )
    with TemporaryDirectory(prefix="zeek-replay-projects-") as projects:
        replay = ReleaseReplay(Path(projects))
        for phase in range(2):
            secret = secrets.token_hex(32)
            with loopback_listener() as listener:
                async with (
                    BrowserReplayGroup() as browser_group,
                    dispatch_service(
                        tmp_path,
                        replay.plans,
                        source_assignments=replay.owners,
                        main_reply=replay.respond,
                        verification_requested=True,
                        port=listener.getsockname()[1],
                        browser_host_secret=secret,
                    ) as (app, client, _, _, calls),
                    paired_browser(
                        app,
                        tmp_path / f"browser-{phase}",
                        secret,
                        listener,
                        background=True,
                        compiled_host=host_bundle if phase else None,
                        resource_group=browser_group,
                    ),
                ):
                    with host_bundle.open("rb") as compiled:
                        digest = hashlib.file_digest(compiled, "sha256").hexdigest()
                    if host_digest is not None:
                        assert digest == host_digest, "The browser build changed during replay"
                        assert app.state.browser_host.capability == first_capability
                    host_digest = digest
                    first_capability = dict(app.state.browser_host.capability)
                    sample(
                        tmp_path,
                        "host",
                        phase=phase,
                        sha256=digest,
                        capability=app.state.browser_host.capability,
                    )
                    if not phase:
                        await replay.register(client)
                        epoch = await allow_dispatch(client)
                    else:
                        retried = await submit(client, replay, epoch, cycle - 1)
                        assert retried.status_code == 202 and retried.json()["objective_id"] == last
                        recovered = (await client.get(f"{ROOT}/objectives/{last}")).json()
                        assert recovered["closure"] == "completed"
                        sample(tmp_path, "restart", completed_boards=cycle)
                    with closing(
                        sqlite3.connect((tmp_path / "zeek.db").as_uri() + "?mode=ro", uri=True)
                    ) as db:
                        while True:
                            beginning = monotonic()
                            last = await complete_board(tmp_path, client, db, replay, epoch, cycle)
                            cycle += 1
                            resources = await browser_group.memory()
                            if heap is not None:
                                resources["service_heap"] = heap.sample()
                            sample(tmp_path, "memory", boards=cycle, **resources)
                            if cycle == 1 or (profile == "burst" and cycle % boards_per_phase == 0):
                                await observe_idle(tmp_path, calls, 600 if long else 1)
                            calls.clear()
                            if not long:
                                if cycle == (phase + 1) * boards_per_phase:
                                    break
                                continue
                            deadline = started + (6 if phase == 0 else 24) * 3600
                            if monotonic() >= deadline:
                                break
                            await asyncio.sleep(
                                max(0, min(deadline, beginning + 300) - monotonic())
                            )
                    if phase and heap is not None:
                        before = heap.sample()
                        collected = gc.collect()
                        after_python = heap.sample()
                        heap.release_unused_pages()
                        sample(
                            tmp_path,
                            "heap_reclamation",
                            before=before,
                            after_python=after_python,
                            after_native=heap.sample(),
                            collected=collected,
                        )
                cleanup = json.loads((tmp_path / f"browser-{phase}" / "cleanup.json").read_text())
                assert cleanup["remaining"] == 0 and cleanup["studioAlive"]
                if profile == "burst":
                    with closing(
                        sqlite3.connect((tmp_path / "zeek.db").as_uri() + "?mode=ro", uri=True)
                    ) as retained:
                        assert retained.execute("PRAGMA quick_check").fetchall() == [("ok",)]
                        assert not retained.execute("PRAGMA foreign_key_check").fetchone()
                    sample(
                        tmp_path,
                        "released",
                        boards=cycle,
                        browser_processes=cleanup["remaining"],
                        service_heap=heap.sample() if heap else None,
                    )
    if long:
        assert cycle >= 240 and monotonic() - started >= 24 * 3600
    else:
        assert cycle == 2 * boards_per_phase
    sample(tmp_path, "complete", boards=cycle, seconds=round(monotonic() - started, 2))
    resources = assess_replay(tmp_path / "replay.jsonl")
    assert resources["resource_scope"] == "browser_job_tree"
    sample(tmp_path, "resource_assessment", **resources)
    if long:
        assert resources["status"] == "passed", resources
    else:
        assert resources["status"] == "not_applicable" and resources["workload_complete"]
