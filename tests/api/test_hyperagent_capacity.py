"""Exercise shared seat reporting through a ten-workspace objective and its native receipts."""

import asyncio
import json
from collections import Counter
from contextlib import asynccontextmanager

from sqlalchemy import func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_session_starts import wait_job
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_native_approvals import decide
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.adapters.storage.api.working_copy_tables import working_copies
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope


@asynccontextmanager
async def release_board(root, *, port=8765):
    names = [
        "Atlas",
        "Beacon",
        "Cedar",
        "Delta",
        "Ember",
        "Fjord",
        "Grove",
        "Harbor",
        "Iris",
        "Jade",
    ]
    paths = [root / name / "project" for name in names]
    lines = [f'Inspect the release note in "{p}".' for p in paths]
    plans = [
        {"outcome": f"Inspect the {name} release record", "workspace_reference": str(p)}
        for name, p in zip(names, paths, strict=True)
    ]
    owners = [
        dict(input_revision=1, quote=line, owner_index=i, participant_indices=[i])
        for i, line in enumerate(lines)
    ]
    entered = asyncio.Queue()
    gates = [asyncio.Event() for _ in paths]
    calls = Counter()

    async def reply(body):
        messages = json.dumps(body["messages"])
        (index,) = [i for i, plan in enumerate(plans) if plan["outcome"] in messages]
        calls[index] += 1
        if calls[index] == 1:
            entered.put_nowait(index)
            await gates[index].wait()
            return tool_stream([("read_file", {"path": "release.txt"})])
        if calls[index] == 2:
            proof = submission(paths=["release.txt"])
            item = proof["report"]["acceptance_items"][0]
            item.update(requirement=lines[index], evidence_kind="inspection")
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        root,
        plans,
        source_assignments=owners,
        main_reply=reply,
        verification_requested=True,
        port=port,
    ) as (app, client, *_):
        for name, path in zip(names, paths, strict=True):
            await register(client, path, name)
            (path / "release.txt").write_text(f"{name} release accepted.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        try:
            yield app, client, epoch, "\n".join(lines), entered, gates
        finally:
            for gate in gates:
                gate.set()


async def capacity(client):
    response = await client.get(ROOT)
    assert response.status_code == 200, response.text
    assert "capacity" in response.json(), "The service does not expose its execution slots."
    return response.json()["capacity"]


async def test_ten_workspaces_share_five_slots_and_publish_one_verified_result(
    tmp_path, monkeypatch
):
    async with release_board(tmp_path) as (app, client, epoch, prompt, entered, gates):
        initial_revision = (await client.get(ROOT)).headers["etag"]
        log, scope = EventLog(app.state.connections.business), EventScope()
        cursor = await log.start(scope, cursor=None, initial="tail")
        assert await capacity(client) == {
            "service_limit": 5,
            "managed_limit": 5,
            "foreground_active": 0,
            "managed_executing": 0,
            "managed_reserved": 0,
            "available": 5,
        }
        manager = app.state.dispatcher.managed
        prepare = manager._prepare
        preparing, proceed = asyncio.Event(), asyncio.Event()

        async def hold_preparation(reservation, admission):
            preparing.set()
            await proceed.wait()
            return await prepare(reservation, admission)

        monkeypatch.setattr(manager, "_prepare", hold_preparation)
        try:
            goal = await accepted(client, epoch, prompt, "one-instruction")
            await asyncio.wait_for(preparing.wait(), 12)
            (lease,) = [
                event
                for event in (await log.read(scope, cursor)).events
                if event.type == "hyper.dispatch.changed"
            ]
            assert lease.payload["objective_id"] == goal and lease.payload["state"] == "leased"
            assert_design_schema("ServerEvent", lease.model_dump(mode="json"))
            budget = await capacity(client)
            assert (
                budget["managed_reserved"],
                budget["managed_executing"],
                budget["available"],
            ) == (1, 0, 4)
            assert Counter(r["activity"] for r in await task_rows(client, goal)) == {
                "preparing_workspace": 1,
                "ready": 9,
            }
        finally:
            proceed.set()
        async with asyncio.timeout(60):
            first = [await entered.get() for _ in range(5)]
        rows = await task_rows(client, goal)
        assert Counter(r["activity"] for r in rows) == {"running": 5, "waiting_capacity": 5}
        waiting = {r["id"] for r in rows if r["activity"] == "waiting_capacity"}
        page = await client.get(
            ROOT + "/tasks", params={"objective_id": goal, "activity": "waiting_capacity"}
        )
        assert page.status_code == 200 and {r["id"] for r in page.json()["items"]} == waiting
        held = (await client.get(f"{ROOT}/tasks/{next(iter(waiting))}")).json()
        assert held["activity"] == "waiting_capacity" and held["session_id"] is None
        db = app.state.connections.business
        async with db.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 5
            assert await conn.scalar(select(func.count()).select_from(working_copies)) == 5
        assert (await capacity(client))["available"] == 0
        state = await client.get(ROOT)
        assert state.headers["etag"] == initial_revision
        for window in (2, 5):
            state = await client.patch(
                ROOT,
                headers={**key(f"window-{window}"), "If-Match": state.headers["etag"]},
                json={"database_epoch": epoch, "max_active_work_items": window},
            )
            assert state.status_code == 200, state.text
            slots = state.json()["capacity"]
            assert (slots["managed_limit"], slots["managed_executing"], slots["available"]) == (
                window,
                5,
                0,
            )
        gates[first[0]].set()
        sixth = await asyncio.wait_for(entered.get(), 25)
        assert sixth not in first
        assert (await capacity(client))["managed_executing"] == 5
        assert Counter(r["activity"] for r in await task_rows(client, goal)) == {
            "running": 5,
            "execution_finished": 1,
            "waiting_capacity": 4,
        }
        for gate in gates:
            gate.set()
        endpoint = f"{ROOT}/objectives/{goal}"
        async with asyncio.timeout(90):
            while True:
                event = db.events_committed
                done = (await client.get(endpoint)).json()
                if done["closure"] == "completed":
                    break
                await event.wait()
        assert done["completion"]["outcome_count"] == 10
        checklist = (await client.get(endpoint + "/requirements")).json()["items"]
        assert len(checklist) == 10 and all(item["state"] == "local_verified" for item in checklist)
        inputs = (await client.get(endpoint + "/inputs")).json()["items"]
        assert len([item for item in inputs if item["issuer_kind"] == "user"]) == 1
        assert [item["id"] for entry in inputs for item in entry.get("completions", [])] == [
            done["completion"]["id"]
        ]
        assert (await capacity(client))["available"] == 5


async def test_approved_checkpoint_waits_for_an_ordinary_session_to_release_its_slot(tmp_path):
    service = tmp_path / "service"
    service.mkdir()
    folder, target = tmp_path / "ledger", tmp_path / "controlled-note.txt"
    occupied, release = asyncio.Event(), asyncio.Event()
    requested = False

    async def respond(body):
        nonlocal requested
        if "Hold the ordinary slot." in json.dumps(body["messages"]):
            occupied.set()
            await release.wait()
        elif not requested:
            requested = True
            return tool_stream([("write_file", {"path": str(target), "content": "Reviewed note"})])
        return chat_stream()

    plans = [{"outcome": "Prepare the note", "workspace_reference": str(folder)}]
    async with dispatch_service(
        service, plans, capacity=1, main_reply=respond, hold_execution=True
    ) as (app, client, release_model, invoked, _):
        await register(client, folder)
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("note"),
            json={
                "database_epoch": epoch,
                "text": f'Prepare a note in "{folder}".',
                "execution_settings": {"permission_level": "full"},
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        owner = (await client.get(path)).json()
        run = owner["run_id"]
        await asyncio.wait_for(invoked.wait(), 5)
        session_path = f"/api/v1/sessions/{owner['session_id']}"
        session = await client.get(session_path)
        tightened = await client.patch(
            session_path,
            headers={"If-Match": session.headers["etag"]},
            json={"permission_level": "workspace_full"},
        )
        assert tightened.status_code == 200, tightened.text
        release_model.set()
        await wait_status(client, run, "waiting_approval")
        (approval,) = (await client.get("/api/v1/approvals", params={"run_id": run})).json()[
            "items"
        ]
        try:
            ordinary = await client.post(
                "/api/v1/sessions",
                headers=key("hold-ordinary"),
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "input": {
                        "content_blocks": [{"type": "text", "text": "Hold the ordinary slot."}]
                    },
                },
            )
            assert ordinary.status_code == 201, ordinary.text
            await asyncio.wait_for(occupied.wait(), 8)
            assert (await client.get(path)).json()["activity"] == "waiting_approval"
            receipt = await decide(client, approval, "approve")
            assert receipt.status_code == 200, receipt.text
            job = await wait_job(client, receipt.json()["approval"]["continuation_job_id"])
            assert job["status"] == "succeeded"
            assert (await client.get(path)).json()["activity"] == "approved_waiting_capacity"
            assert not target.exists()
        finally:
            release.set()
        await wait_status(client, run, "succeeded")
        assert target.read_text(encoding="utf-8") == "Reviewed note"
