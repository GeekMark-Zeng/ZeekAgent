"""Time a real HTTP control request made as a native coordination plan starts to publish."""

import asyncio
import json
import math
import os
from time import perf_counter

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.api.hyperagent_paired_browser import browser_server, loopback_listener
from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_targets import placements, register
from zeekagent.adapters.storage.internal.persistence.hyperagent.planning import PlanningJournal
from zeekagent.config import AppSettings


async def independent_objectives(root, count):
    workspace = root / "Atlas"
    proposal = {"outcome": "Inspect the release", "workspace_reference": str(workspace)}
    async with planner(root, [proposal]) as (_, client, _, _, release):
        await register(client, workspace, "Atlas")
        release.set()
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        targets = []
        for i in range(count):
            goal = await accepted(
                client, epoch, f'Inspect the release in "{workspace}".', f"other-{i}"
            )
            assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 1
            targets.append(goal)
        return targets


async def registered_items(client, goal):
    choices = []
    page = await placements(client, goal, limit=200)
    while True:
        choices.extend(page["items"])
        if not page["next_cursor"]:
            break
        page = await placements(client, goal, cursor=page["next_cursor"], limit=200)
    assert choices[-1]["state"] == "needs_reference" and choices[-1]["work_item_id"] is None
    items = [row["work_item_id"] for row in choices[:-1]]
    assert len(items) == len(set(items)) == 1000 and None not in items
    return items


async def test_control_can_follow_a_durable_plan_before_its_commit_callback_returns(
    tmp_path, monkeypatch
):
    (other,) = await independent_objectives(tmp_path, 1)
    path = tmp_path / "controlled" / "project"
    proposals = [
        {"outcome": f"Review item {i}", "workspace_reference": str(path)} for i in range(300)
    ]
    writing, persist, durable, finish = (asyncio.Event() for _ in range(4))
    connection = None
    publish, commit = PlanningJournal.publish, AsyncConnection.commit

    async def observe(journal, tx, lease, result):
        nonlocal connection
        await publish(journal, tx, lease, result)
        connection = tx.connection

    async def controlled_commit(conn):
        if conn is not connection:
            return await commit(conn)
        writing.set()
        await persist.wait()
        await commit(conn)
        durable.set()
        await finish.wait()

    monkeypatch.setattr(PlanningJournal, "publish", observe)
    monkeypatch.setattr(AsyncConnection, "commit", controlled_commit)
    async with planner(tmp_path, proposals) as (app, client, _, _, release):
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        other_url = f"{ROOT}/objectives/{other}"
        before = await client.get(other_url)
        goal = await accepted(client, epoch, f'Review the manifest in "{path}".', "publish")
        release.set()
        await asyncio.wait_for(writing.wait(), 8)
        stop = asyncio.create_task(
            client.post(
                other_url + "/stop",
                params={"plan_view": "summary"},
                headers={**key("follow-durable-plan"), "If-Match": before.headers["etag"]},
                json={"database_epoch": epoch},
            )
        )
        native_started, native_entered = asyncio.Event(), asyncio.Event()

        async def native_write():
            native_started.set()
            async with app.state.connections.business.native_checkpoint_write():
                native_entered.set()

        native = None
        try:
            pending = (
                await client.get(f"{ROOT}/objectives/{goal}", params={"plan_view": "summary"})
            ).json()
            assert pending["work_item_count"] == 0 and not stop.done()
            persist.set()
            await asyncio.wait_for(durable.wait(), 2)
            committed = (
                await client.get(f"{ROOT}/objectives/{goal}", params={"plan_view": "summary"})
            ).json()
            assert committed["work_item_count"] == len(proposals)
            stopped = await asyncio.wait_for(asyncio.shield(stop), 1)
            assert stopped.status_code == 202 and stopped.json()["intent"] == "stopped"
            native = asyncio.create_task(native_write())
            await native_started.wait()
            assert not native_entered.is_set()
        finally:
            persist.set()
            finish.set()
            await stop
            if native is not None:
                await native
        assert native_entered.is_set()


async def stop_while_publishing(client, epoch, other, message, entered, release, start, replan):
    release.clear()
    entered.clear()
    other_url = f"{ROOT}/objectives/{other}"
    before = await client.get(other_url, params={"plan_view": "summary"})
    goal = await accepted(client, epoch, message, "large-" + other)
    await asyncio.wait_for(entered.wait(), 8)
    previous = None
    if replan:
        release.set()
        initial = await wait_plan(client, goal, "proposed")
        assert initial["work_item_count"] == 1000
        previous = await registered_items(client, goal)
        release.clear()
        entered.clear()
        extra = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("replan-" + other),
            json={"database_epoch": epoch, "text": "Check these releases again.\n" + message},
        )
        assert extra.status_code == 202
        await asyncio.wait_for(entered.wait(), 8)
    release.set()
    started = await asyncio.wait_for(start.get(), 20)
    stopped = await client.post(
        other_url + "/stop",
        params={"plan_view": "summary"},
        headers={**key("stop-" + other), "If-Match": before.headers["etag"]},
        json={"database_epoch": epoch},
    )
    elapsed = (perf_counter() - started) * 1000
    assert stopped.status_code == 202 and stopped.json()["intent"] == "stopped"
    assert (await client.get(other_url)).json()["intent"] == "stopped"
    summary = await wait_plan(client, goal, "proposed")
    assert summary["work_item_count"] == 1000
    current = await registered_items(client, goal)
    if previous is not None:
        assert current == previous
    waiting = await tasks(client, goal, state="waiting_dependency")
    assert [row["id"] for row in waiting["items"]] == [current[-1]]
    return elapsed


@pytest.mark.parametrize("replan", [False, True], ids=["first-plan", "replan"])
async def test_stopping_another_objective_during_publication_of_a_thousand_items(
    tmp_path, monkeypatch, replan, record_property
):
    repeats = 21 if os.environ.get("ZEEK_LOAD_TEST") == "1" else 1
    others = await independent_objectives(tmp_path, repeats)
    roots = [tmp_path / f"unit-{i:03}" / "project" for i in range(100)]
    proposals = [
        {"outcome": f"Check release {i:04}", "workspace_reference": str(roots[i % len(roots)])}
        for i in range(1000)
    ]
    proposals.append({"outcome": "Check an unspecified workspace", "workspace_reference": None})
    message = "Check the releases.\n" + "\n".join(f'"{path}"' for path in roots)
    start = asyncio.Queue()
    publish = PlanningJournal.publish
    publication_ms = []
    stop_ms = []

    async def observe(journal, tx, lease, result):
        if result.input_revision != (2 if replan else 1):
            return await publish(journal, tx, lease, result)
        began = perf_counter()
        start.put_nowait(began)
        await publish(journal, tx, lease, result)
        publication_ms.append((perf_counter() - began) * 1000)

    monkeypatch.setattr(PlanningJournal, "publish", observe)
    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        async with (
            planner(
                tmp_path,
                proposals,
                dependencies=[link(0, 999, "Release notes")],
                settings=AppSettings(data_dir=tmp_path, port=port),
            ) as (app, _, _, entered, release),
            browser_server(app, listener),
            httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client,
        ):
            for i, path in enumerate(roots):
                await register(client, path, f"Unit {i:03}")
            epoch = (await client.get(ROOT)).json()["database_epoch"]
            for other in others:
                stop_ms.append(
                    await stop_while_publishing(
                        client, epoch, other, message, entered, release, start, replan
                    )
                )
    assert len(stop_ms) == len(publication_ms) == repeats
    for name, values in (("publication_ms", publication_ms), ("stop_ms", stop_ms)):
        record_property(name, json.dumps([round(value, 2) for value in values]))
    p95 = sorted(stop_ms)[math.ceil(repeats * 0.95) - 1]
    assert p95 <= 300, f"Stopping another objective took {p95:.1f} ms at p95"
