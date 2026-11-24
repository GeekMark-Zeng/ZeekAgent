"""Replanning must keep the original work and its recovery decision together."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_directed_inputs import send, source_record
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import placements
from tests.api.test_operations import evidence, unknown
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_snapshot_continuation import answer


@pytest.mark.parametrize("interruption", ["unknown-effect", "interrupted-question"])
async def test_a_repeated_workspace_path_cannot_replace_work_awaiting_recovery(
    tmp_path, interruption
):
    path = tmp_path / "North" / "project"
    original = f'Check the inventory in "{path}".'
    addition = f'Check the dispatch column in "{path}".'
    plan = [dict(outcome="Inspect the North inventory", workspace_reference=str(path))]
    claims = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    replies = []
    started, finish = asyncio.Event(), asyncio.Event()

    async def respond(body):
        replies.append(json.dumps(body["messages"]))
        if interruption == "interrupted-question" and len(replies) == 1:
            return tool_stream([("ask_user", {"prompt": "Which release?"})])
        if interruption == "unknown-effect" and len(replies) == 1:
            started.set()
            await finish.wait()
        return chat_stream()

    def service():
        return dispatch_service(tmp_path, plan, source_assignments=claims, main_reply=respond)

    async with service() as (app, client, *_):
        await register(client, path, "North")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "inventory")
        (first,) = await dispatched(client, goal, 1)
        run = first["run_id"]
        db = app.state.connections.business
        if interruption == "unknown-effect":
            try:
                await asyncio.wait_for(started.wait(), 8)
                effect = await unknown(app, await app.state.runs.get(run))
            finally:
                finish.set()
            await wait_status(client, run, "succeeded", database=db)
        else:
            current = await wait_status(client, run, "waiting_input", database=db)
            (question,) = (await client.get(f"/api/v1/runs/{run}/questions")).json()["items"]
            await app.state.runs.finish(
                run, current["generation"], "recovery_required", "Interrupted for restart."
            )
        calls = len(replies)
        claims.append(
            dict(input_revision=2, quote=addition, owner_index=0, participant_indices=[0])
        )
        receipt = await send(client, goal, epoch, addition, "dispatch-column")
        await wait_plan(client, goal, "proposed")
        (placement,) = (await placements(client, goal))["items"]
        assert placement["work_item_id"] == first["id"]
        (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
        assert (delivery["session_id"], delivery["state"], delivery["reason"]) == (
            first["session_id"],
            "pending",
            "recovery_required",
        )
        assert len(replies) == calls
        assert (
            len(await task_rows(client, goal))
            == len((await client.get("/api/v1/sessions")).json()["items"])
            == 1
        )

    async with service() as (app, client, *_):
        db = app.state.connections.business
        if interruption == "unknown-effect":
            artifact = await evidence(client)
            decided = await client.post(
                f"/api/v1/operations/{effect.id}/resolutions",
                headers={"If-Match": f'"{effect.version}"', **key("review-effect")},
                json=dict(
                    expected_version=effect.version,
                    action_digest=effect.action_digest,
                    outcome="confirmed_not_executed",
                    evidence_artifact_ids=[artifact["id"]],
                    note="Inspected the target.",
                ),
            )
            assert decided.status_code == 200, decided.text
        else:
            async with asyncio.timeout(10):
                while True:
                    signal = db.events_committed
                    current = (await client.get("/api/v1/runs/" + run)).json()
                    if current["status"] == "waiting_input":
                        break
                    await signal.wait()
            (pending,) = (await client.get(f"/api/v1/runs/{run}/questions")).json()["items"]
            assert (pending["id"], pending["status"]) == (question["id"], "pending")
            await answer(client, run, pending, "November")
        async with asyncio.timeout(10):
            while True:
                signal = db.events_committed
                (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
                if delivery["state"] == "delivered":
                    break
                await signal.wait()
        task = (await client.get(f"{ROOT}/tasks/{first['id']}")).json()
        assert (task["session_id"], task["development_id"]) == (
            first["session_id"],
            first["development_id"],
        )
        assert (task["run_id"] == run) == (interruption == "interrupted-question")
        await wait_status(client, task["run_id"], "succeeded", database=db)
        assert any("Check the dispatch column" in request for request in replies[calls:])
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
async def test_replanning_preserves_the_terminal_task_while_an_independent_peer_finishes(
    tmp_path, terminal
):
    paths = [tmp_path / name / "project" for name in ("North", "West")]
    lines = [f'Inspect the register in "{path}".' for path in paths]
    extra = f'Review the later entries in "{paths[0]}".'
    plans = [dict(outcome="Inspect North", workspace_reference=str(paths[0]))]
    claims = [dict(input_revision=1, quote=lines[0], owner_index=0, participant_indices=[0])]
    working, finish = asyncio.Event(), asyncio.Event()

    async def respond(body):
        if "Inspect North" in json.dumps(body["messages"]):
            working.set()
            await finish.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plans, source_assignments=claims, main_reply=respond) as (
        app,
        client,
        *_,
    ):
        for path in paths:
            await register(client, path, path.parent.name)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, lines[0], "open")
        (first,) = await dispatched(client, goal, 1)
        db = app.state.connections.business
        try:
            await asyncio.wait_for(working.wait(), 8)
            run = await wait_status(client, first["run_id"], "running", database=db)
            if terminal == "failed":
                await app.state.runs.finish(
                    run["id"], run["generation"], "failed", "Provider failed."
                )
            else:
                stopped = await client.post(
                    f"/api/v1/runs/{run['id']}/cancel",
                    headers={"If-Match": f'"{run["version"]}"', **key("cancel-native")},
                    json={
                        "expected_version": run["version"],
                        "expected_generation": run["generation"],
                        "reason": "User stopped the task.",
                    },
                )
                assert stopped.status_code == 202, stopped.text
        finally:
            finish.set()
        await wait_status(client, run["id"], terminal, database=db)
        plans.append(dict(outcome="Inspect West", workspace_reference=str(paths[1])))
        claims.extend(
            dict(input_revision=2, quote=text, owner_index=i, participant_indices=[i])
            for i, text in enumerate((extra, lines[1]))
        )
        receipt = await send(client, goal, epoch, extra + "\n" + lines[1], "extend")
        await wait_plan(client, goal, "proposed")
        current = (await placements(client, goal))["items"]
        async with asyncio.timeout(10):
            while True:
                signal = db.events_committed
                peer = (await client.get(f"{ROOT}/tasks/{current[1]['work_item_id']}")).json()
                if peer.get("run_id"):
                    break
                await signal.wait()
        await wait_status(client, peer["run_id"], "succeeded", database=db)
        original = (await client.get(f"{ROOT}/tasks/{first['id']}")).json()
        assert original["run_id"] == run["id"]
        assert (await client.get("/api/v1/runs/" + run["id"])).json()["status"] == terminal
        entries = (await source_record(client, goal, receipt)).get("deliveries", [])
        if terminal == "failed":
            (delivery,) = entries
            assert (delivery["work_item_id"], delivery["state"], delivery["reason"]) == (
                first["id"],
                "pending",
                "recovery_required",
            )
        else:
            assert original["intent"] == "stopped" and not entries
            assert current[0]["state"] == "needs_reference" and not current[0]["work_item_id"]
        turns = (await client.get(f"/api/v1/sessions/{first['session_id']}/turns")).json()["items"]
        assert len(turns) == 1 and turns[0]["effective_run_id"] == run["id"]
