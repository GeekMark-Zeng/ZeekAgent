"""Time native slot replacement independently of plan generation, copy preparation and model I/O."""

import asyncio
import json
import math
import os
import re
import sqlite3
from collections import deque
from contextlib import closing
from datetime import UTC, datetime
from itertools import pairwise
from time import perf_counter
from unittest.mock import AsyncMock, patch

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_task_controls import change
from tests.integration.test_models import chat_stream
from zeekagent.adapters.storage.api.hyperagent import DispatchJournal

SLOTS = 5
SAMPLES = 21
TOTAL = 1030
OUTCOME = re.compile(r"Inspect release number (\d{4})\b")


async def register_plan(root):
    root.mkdir()
    paths = [root / f"unit-{i:03}" / "project" for i in range(100)]
    proposals = [
        {"outcome": f"Inspect release number {i:04}", "workspace_reference": str(paths[i % 100])}
        for i in range(TOTAL)
    ]

    # Seed real assignments and grants first. No scheduler hook is installed in a measured service.
    async def reply(_):
        return chat_stream()

    with patch.object(DispatchJournal, "reserve", AsyncMock(return_value=None)):
        async with dispatch_service(root, proposals, main_reply=reply) as (app, client, *_):
            for i, path in enumerate(paths):
                await register(client, path, f"Unit {i:03}")
            epoch = await allow_dispatch(client, SLOTS)
            prompt = "Review the releases in these workspaces.\n" + "\n".join(
                f'"{p}"' for p in paths
            )
            goal = await accepted(client, epoch, prompt, "load-objective")
            async with asyncio.timeout(120):
                while True:
                    committed = app.state.connections.business.events_committed
                    detail = (
                        await client.get(
                            f"{ROOT}/objectives/{goal}", params={"plan_view": "summary"}
                        )
                    ).json()
                    if (
                        detail["work_item_count"] == TOTAL
                        and detail["planning"]["status"] == "proposed"
                    ):
                        return goal
                    await committed.wait()


def sample_database(source, target, ready):
    target.mkdir()
    with (
        closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(target / "zeek.db")) as db,
    ):
        original.backup(db)
        owners = list(
            db.execute(
                "SELECT work_item_id FROM zeek_hyper_target_resolutions ORDER BY proposal_index"
            )
        )
        assert len(owners) == TOTAL
        parked = owners[ready + SLOTS :]
        db.executemany(
            "UPDATE zeek_hyper_work_items SET intent='paused', version=version+1, "
            "control_epoch=control_epoch+1 WHERE id=?",
            parked,
        )
        db.commit()
        assert db.execute("PRAGMA foreign_key_check").fetchone() is None
        return deque(row[0] for row in parked)


def release_times(db, previous, following):
    def binding(index):
        return db.execute(
            "SELECT a.run_id, a.work_item_id FROM zeek_hyper_target_resolutions t "
            "JOIN zeek_hyper_assignments a ON a.work_item_id=t.work_item_id "
            "WHERE t.proposal_index=?",
            (index,),
        ).fetchone()

    finished_run, _ = binding(previous)
    next_run, next_item = binding(following)
    finished = db.execute(
        "SELECT committed_at FROM zeek_events WHERE run_id=? AND type='run.finished' "
        "AND json_extract(payload_json,'$.status')='succeeded'",
        (finished_run,),
    ).fetchone()
    lease = db.execute(
        "SELECT committed_at FROM zeek_events WHERE type='hyper.dispatch.changed' "
        "AND json_extract(payload_json,'$.task_id')=? "
        "AND json_extract(payload_json,'$.state')='leased'",
        (next_item,),
    ).fetchall()
    assert finished and len(lease) == 1
    queued = db.execute("SELECT created_at FROM zeek_runs WHERE id=?", (next_run,)).fetchone()[0]
    running = db.execute(
        "SELECT committed_at FROM zeek_events WHERE run_id=? AND type='run.status' "
        "AND json_extract(payload_json,'$.status')='running'",
        (next_run,),
    ).fetchone()[0]
    return [datetime.fromisoformat(t) for t in (finished[0], lease[0][0], queued, running)]


async def refill_samples(directory, goal, ready, parked):
    entered = asyncio.Queue()
    gates = {}
    closing_service = False
    inflight = peak = 0

    async def respond(body):
        nonlocal inflight, peak
        numbers = {
            int(i)
            for message in body.get("messages", [])
            for i in OUTCOME.findall(str(message.get("content", "")))
        }
        if len(numbers) == 1 and not closing_service:
            item = numbers.pop()
            if item not in gates:
                gates[item] = asyncio.Event()
                entered.put_nowait((item, datetime.now(UTC)))
                inflight += 1
                peak = max(peak, inflight)
                try:
                    await gates[item].wait()
                finally:
                    inflight -= 1
        return chat_stream()

    async with dispatch_service(directory, [], main_reply=respond, capacity=SLOTS) as (
        _,
        client,
        *_,
    ):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        samples = []
        try:
            active = deque([await asyncio.wait_for(entered.get(), 60) for _ in range(SLOTS)])
            with closing(
                sqlite3.connect((directory / "zeek.db").as_uri() + "?mode=ro", uri=True)
            ) as db:
                start = perf_counter()
                first_sequence = db.execute("SELECT max(sequence) FROM zeek_events").fetchone()[0]
                for i in range(SAMPLES):
                    if i:
                        item = parked.popleft()
                        reply = await change(
                            client, f"{ROOT}/tasks/{item}", "resume", epoch, f"refill-{i}"
                        )
                        assert reply.status_code == 202, reply.text
                    capacity = (await client.get(ROOT)).json()["capacity"]
                    assert (capacity["managed_executing"], capacity["available"]) == (SLOTS, 0)
                    assert db.execute("SELECT count(*) FROM zeek_runs").fetchone()[0] == i + SLOTS
                    assert (
                        db.execute(
                            "SELECT count(*) FROM zeek_hyper_work_items WHERE intent='active' "
                            "AND dispatch_state='ready' AND session_id IS NULL"
                        ).fetchone()[0]
                        == ready
                    )
                    prior, _ = active.popleft()
                    released = datetime.now(UTC)
                    gates[prior].set()
                    following, invoked = await asyncio.wait_for(entered.get(), 45)
                    active.append((following, invoked))
                    finished, lease, queued, running = release_times(db, prior, following)
                    times = [released, finished, lease, queued, running, invoked]
                    assert times == sorted(times)
                    samples.append(
                        [(right - left).total_seconds() * 1000 for left, right in pairwise(times)]
                        + [(invoked - released).total_seconds() * 1000]
                    )
                count = db.execute(
                    "SELECT count(*) FROM zeek_events WHERE sequence>?", (first_sequence,)
                ).fetchone()[0]
                event_rate = count / (perf_counter() - start)
        finally:
            try:
                path = f"{ROOT}/objectives/{goal}"
                view = {"plan_view": "summary"}
                state = await client.get(path, params=view)
                stopped = await client.post(
                    path + "/stop",
                    params=view,
                    headers={**key("stop"), "If-Match": state.headers["etag"]},
                    json={"database_epoch": epoch},
                )
                assert stopped.status_code == 202, stopped.text
            finally:
                closing_service = True
                for gate in gates.values():
                    gate.set()
        assert peak == SLOTS
        return samples, peak, event_rate


@pytest.mark.skipif(
    os.environ.get("ZEEK_LOAD_TEST") != "1", reason="Isolated slot refill acceptance"
)
async def test_native_slot_refill_across_three_backlog_sizes(tmp_path, record_property):
    template = tmp_path / "seed"
    goal = await register_plan(template)
    for size in (10, 100, 1000):
        directory = tmp_path / f"size-{size}"
        parked = await asyncio.to_thread(sample_database, template / "zeek.db", directory, size)
        samples, peak, event_rate = await refill_samples(directory, goal, size, parked)
        fields = ("finish", "refill", "prepare", "claim", "model", "end_to_end")
        report = {}
        for name, values in zip(fields, zip(*samples, strict=True), strict=True):
            ordered = sorted(values)
            report[name] = {
                f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3) for p in (95, 99)
            }
        record_property(f"ready_{size}_ms", json.dumps(report))
        record_property(f"ready_{size}_peak_workspace_model_calls", peak)
        record_property(f"ready_{size}_events_per_second", round(event_rate, 1))
        assert report["refill"]["p95"] <= 250, report
