"""A released slot serves eligible objectives fairly without rereading the ready backlog."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

from sqlalchemy import event

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    control,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_queue_scale import extend_queue
from tests.integrations.test_models import chat_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.api.hyperagent import DispatchJournal


async def test_workspace_rotation_continues_from_the_last_accepted_turn_after_restart(tmp_path):
    paths = [tmp_path / name / "project" for name in ("Atlas", "Beacon")]
    proposals = [
        {"outcome": f"Review {path.parent.name} part {i}", "workspace_reference": str(path)}
        for path in paths
        for i in range(2)
    ]
    async with dispatch_service(tmp_path, proposals, capacity=1, hold_execution=True) as (
        app,
        client,
        release,
        entered,
        _,
    ):
        for path in paths:
            await register(client, path, path.parent.name)
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, f'Review "{paths[0]}" and "{paths[1]}".', "both")
        await asyncio.wait_for(entered.wait(), 10)
        (first,) = [r for r in await task_rows(client, goal) if r["state"] == "dispatched"]
        await control(client, goal, epoch, "pause")
        release.set()
        detail = (await client.get(f"{ROOT}/tasks/{first['id']}")).json()
        await wait_status(
            client, detail["run_id"], "succeeded", database=app.state.connections.business
        )

    async with dispatch_service(tmp_path, proposals, capacity=1, hold_execution=True) as (
        _,
        client,
        _,
        entered,
        _,
    ):
        before = await task_rows(client, goal)
        assert len(before) == 4 and not entered.is_set()
        await control(client, goal, epoch, "resume")
        await asyncio.wait_for(entered.wait(), 10)
        (other,) = [
            r
            for r in await task_rows(client, goal)
            if r["id"] != first["id"] and r["state"] == "dispatched"
        ]
        assert other["workspace_id"] != first["workspace_id"]


async def test_new_objective_gets_a_turn_before_another_priority_item_from_the_served_goal(
    tmp_path,
):
    project = tmp_path / "ledger"
    large = [
        {"outcome": f"Count collection {i}", "workspace_reference": str(project)} for i in range(3)
    ]
    small = {"outcome": "Check the release tag", "workspace_reference": str(project)}
    entered = asyncio.Queue()
    gates = {}
    stopping = False

    def plan(messages):
        proposals = [small] if "separate tag request" in messages else large
        return {"summary": "Review the ledger", "proposals": proposals, "dependencies": []}

    async def respond(body):
        content = json.dumps(body["messages"])
        for proposal in [*large, small]:
            outcome = proposal["outcome"]
            if outcome in content and outcome not in gates and not stopping:
                gates[outcome] = asyncio.Event()
                entered.put_nowait(outcome)
                await gates[outcome].wait()
                break
        return chat_stream()

    async with dispatch_service(
        tmp_path, [], capacity=1, main_reply=respond, planning_reply=plan
    ) as (_, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client, window=1)
        try:
            first_goal = await accepted(
                client, epoch, f'Count the records in "{project}".', "large"
            )
            first = await asyncio.wait_for(entered.get(), 10)
            remaining = [
                row for row in await task_rows(client, first_goal) if row["outcome"] != first
            ]
            assert len(remaining) == 2 and all(
                r["activity"] == "waiting_capacity" for r in remaining
            )
            urgent = remaining[-1]
            changed = await client.patch(
                f"{ROOT}/tasks/{urgent['id']}/priority",
                headers={**key("priority"), "If-Match": f'"{urgent["version"]}"'},
                json={"objective_id": first_goal, "database_epoch": epoch, "priority": "urgent"},
            )
            assert changed.status_code == 200 and changed.json()["priority"] == "urgent"
            second_goal = await accepted(
                client, epoch, f'Handle a separate tag request in "{project}".', "small"
            )
            await wait_plan(client, second_goal, "proposed")
            (waiting,) = await task_rows(client, second_goal)
            detail = (await client.get(f"{ROOT}/tasks/{waiting['id']}")).json()
            assert detail["activity"] == "waiting_capacity" and detail["session_id"] is None
            gates[first].set()
            second = await asyncio.wait_for(entered.get(), 10)
            assert second == small["outcome"]
            gates[second].set()
            assert await asyncio.wait_for(entered.get(), 10) == urgent["outcome"]
        finally:
            stopping = True
            for gate in gates.values():
                gate.set()


async def test_a_paused_goal_at_the_head_does_not_hide_another_eligible_goal(tmp_path):
    path = tmp_path / "ledger"
    plan = [{"outcome": "Inspect the ledger", "workspace_reference": str(path)}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        await register(client, path)
        journal = DispatchJournal(app.state.connections.business)
        with patch.object(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        ):
            epoch = await allow_dispatch(client)
            goals = []
            for name in ("statement", "release"):
                goal = await accepted(client, epoch, f'Review the {name} in "{path}".', name)
                await wait_plan(client, goal, "proposed")
                goals.append(goal)
            paused, active = sorted(goals)
            await control(client, paused, epoch, "pause")
            reserved = await journal.reserve(5)
            assert reserved and reserved.binding.objective_id == active
            assert all(r["activity"] == "paused" for r in await task_rows(client, paused))


async def test_claiming_one_eligible_slot_does_not_scan_every_item_in_its_workspace(
    tmp_path, record_property
):
    project = tmp_path / "Atlas"
    proposal = {"outcome": "Inspect release 00000", "workspace_reference": str(project)}
    with patch.object(DispatchJournal, "reserve", AsyncMock(return_value=None)):
        async with dispatch_service(tmp_path, [proposal]) as (_, client, *_):
            await register(client, project)
            epoch = await allow_dispatch(client)
            goal = await accepted(client, epoch, f'Inspect the releases in "{project}".', "queue")
            assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 1

    app = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with app.router.lifespan_context(app):
        db = app.state.connections.business
        journal = DispatchJournal(db)
        steps = 0

        def configure(conn, _):
            def count():
                nonlocal steps
                steps += 100
                return 0

            conn.run_async(lambda raw: raw.set_progress_handler(count, 100))

        engine = db.engine.sync_engine
        event.listen(engine, "connect", configure)
        costs = []
        try:
            for size in (10, 1000):
                await asyncio.to_thread(extend_queue, tmp_path / "zeek.db", size)
                await db.engine.dispose()
                before = steps
                reserved = await journal.reserve(5)
                assert reserved and reserved.binding.objective_id == goal and reserved.routes
                costs.append(steps - before)
                async with db.transaction() as tx:
                    await journal.settle(tx, reserved.transition, reserved.token, "released")
            record_property("sqlite_vm_steps_10", costs[0])
            record_property("sqlite_vm_steps_1000", costs[1])
            assert 0 < costs[0] and costs[1] <= costs[0] * 1.25 + 1000, costs
        finally:
            event.remove(engine, "connect", configure)
