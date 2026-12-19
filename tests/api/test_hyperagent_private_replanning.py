"""Keep addressed duties with their original recipients when a public plan changes order."""

import asyncio
import json
from collections import Counter

import pytest
from sqlalchemy import func, update

from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register, task_rows
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import mandates, transitions


async def final_notice(client, db, goal):
    async with asyncio.timeout(20):
        while True:
            changed = db.events_committed
            value = (await client.get(f"{ROOT}/objectives/{goal}")).json()
            if value["closure"] == "completed":
                return value["completion"]
            await changed.wait()


@pytest.mark.parametrize("arrival", ["delivered", "pending"])
async def test_reordered_plan_preserves_each_private_duty_and_delivers_it_only_once(
    tmp_path, arrival
):
    names = ("North", "South", "West")
    paths = [tmp_path / n / "project" for n in names]
    original = [f'Inspect the {n} edition in "{p}".' for n, p in zip(names, paths, strict=True)]
    proposals = [
        dict(outcome=f"Review the {name} edition", workspace_reference=str(p))
        for name, p in zip(names, paths, strict=True)
    ]
    model_plan = list(proposals[:2])
    claims = [
        dict(input_revision=1, quote=line, owner_index=i, participant_indices=[i])
        for i, line in enumerate(original[:2])
    ]
    markers = ("NORTH_PRIVATE_218", "SOUTH_PRIVATE_054")
    notes = []
    release = asyncio.Event()
    count = Counter()
    received = set()
    in_model = [asyncio.Event(), asyncio.Event()]
    if arrival == "delivered":
        release.set()

    async def reply(body):
        text = json.dumps(body["messages"])
        (owner,) = [i for i, p in enumerate(proposals) if p["outcome"] in text]
        if owner < 2 and markers[owner] in text and owner not in received:
            # Steering may interrupt the first file read. Inspect again under the new request.
            received.add(owner)
            count[owner] = 0
        count[owner] += 1
        if owner < 2:
            in_model[owner].set()
            await release.wait()
        step = (count[owner] - 1) % 3
        if step == 0:
            return tool_stream([("read_file", {"path": "record.txt"})])
        if step == 1:
            checks = [original[owner]]
            if owner < 2 and markers[owner] in text:
                checks.append(notes[owner])
            proof = submission(paths=["record.txt"])
            template = proof["report"]["acceptance_items"][0]
            proof["report"]["acceptance_items"] = [
                {**template, "requirement": line, "evidence_kind": "inspection"} for line in checks
            ]
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        model_plan,
        source_assignments=claims,
        main_reply=reply,
        verification_requested=True,
    ) as (app, client, _, _, traffic):
        for name, path in zip(names, paths, strict=True):
            await register(client, path, name)
            (path / "record.txt").write_text(name, encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(original[:2]), "open")
        db = app.state.connections.business
        base = f"{ROOT}/objectives/{goal}"
        try:
            before = sorted(await dispatched(client, goal, 2), key=lambda w: w["outcome"])
            await asyncio.wait_for(asyncio.gather(*(gate.wait() for gate in in_model)), 12)
            if arrival == "delivered":
                assert (await final_notice(client, db, goal))["outcome_count"] == 2
            notes.extend(
                f"For {w['id']}: check field {m}." for w, m in zip(before, markers, strict=True)
            )
            private = await send(client, goal, epoch, "\n".join(notes), "private")
            if arrival == "delivered":
                assert (await final_notice(client, db, goal))["outcome_count"] == 4
                # The preceding client journaled the instruction without original source ranges.
                async with db.transaction() as tx:
                    await tx.connection.execute(
                        update(transitions)
                        .where(
                            transitions.c.scope_id == before[0]["id"],
                            transitions.c.action == "deliver_input",
                        )
                        .values(
                            coordinator_binding_snapshot=func.json_remove(
                                transitions.c.coordinator_binding_snapshot, "$.source_ranges"
                            )
                        )
                    )
            old_checks = (await client.get(base + "/requirements")).json()["items"]
            old_proofs = {r["text"]: r.get("evidence") for r in old_checks if r["text"] in notes}
            model_plan[:] = [proposals[i] for i in (1, 2, 0)]
            claims[0].update(owner_index=2, participant_indices=[2])
            claims[1].update(owner_index=0, participant_indices=[0])
            claims.append(
                dict(input_revision=3, quote=original[2], owner_index=1, participant_indices=[1])
            )
            await send(client, goal, epoch, original[2], "add-west")
            await wait_plan(client, goal, "proposed")
            after = (await placements(client, goal))["items"]
            assert [after[i]["work_item_id"] for i in (2, 0)] == [w["id"] for w in before]
            release.set()
            assert (await final_notice(client, db, goal))["outcome_count"] == 5
            checks = {
                row["text"]: row
                for row in (await client.get(base + "/requirements")).json()["items"]
            }
            assert set(checks) == {*original, *notes}
            for index, note in enumerate(notes):
                row = checks[note]
                assert (
                    row["state"] == "local_verified" and row["owner_task_id"] == before[index]["id"]
                )
                if arrival == "delivered":
                    assert row["evidence"] == old_proofs[note]
                else:
                    (receipt,) = await native_inputs(client, before[index]["run_id"])
                    assert (
                        receipt["status"] == "applied"
                        and receipt["input"]["content_blocks"][0]["text"] == note
                    )
            deliveries = (await source_record(client, goal, private))["deliveries"]
            assert [(d["work_item_id"], d["state"]) for d in deliveries] == [
                (w["id"], "delivered") for w in before
            ]
            planning = [m for m in traffic if "Propose the outcomes" in m]
            assert len(planning) == 2 and all(
                marker not in m for m in planning for marker in markers
            )
            for i, p in enumerate(proposals):
                local = [
                    m for m in traffic if p["outcome"] in m and "Propose the outcomes" not in m
                ]
                assert local and all(markers[j] not in m for m in local for j in range(2) if j != i)
            assert (
                len(await task_rows(client, goal))
                == len((await client.get("/api/v1/sessions")).json()["items"])
                == 3
            )
        finally:
            release.set()


@pytest.mark.parametrize("authorization", ["active", "revoked"])
async def test_replanning_a_queued_task_requires_its_own_private_grant(tmp_path, authorization):
    path = tmp_path / "North" / "project"
    original = f'Inspect the North edition in "{path}".'
    addition = f'Inspect the release date in "{path}".'
    plan = [dict(outcome="Inspect the North edition", workspace_reference=str(path))]
    claims = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (
        app,
        client,
        *_,
        traffic,
    ):
        workspace = (await register(client, path, "North"))["id"]
        policy = policy_url(workspace)
        assert (
            await change(client, workspace, await client.get(policy), "paused", "hold")
        ).status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "north")
        await wait_plan(client, goal, "proposed")
        (old,) = (await placements(client, goal))["items"]
        item = old["work_item_id"]
        note = f"For {item}: also inspect the reserved field NORTH_951."
        receipt = await send(client, goal, epoch, note, "private")
        db = app.state.connections.business
        if authorization == "revoked":
            async with db.transaction() as tx:
                withdrawn = await tx.connection.execute(
                    update(mandates)
                    .where(
                        mandates.c.work_item_id == item,
                        mandates.c.issuer_ref == receipt["input_id"],
                    )
                    .values(status="revoked")
                )
                assert withdrawn.rowcount == 1
        claims.append(
            dict(input_revision=3, quote=addition, owner_index=0, participant_indices=[0])
        )
        await send(client, goal, epoch, addition, "north-again")
        await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
        if authorization == "revoked":
            assert target["state"] == "needs_reference" and not target["work_item_id"]
            assert (delivery["work_item_id"], delivery["state"]) == (item, "superseded")
            assert not (await client.get("/api/v1/sessions")).json()["items"]
            return
        assert (target["work_item_id"], delivery["reason"]) == (item, "awaiting_assignment")
        assert (
            await change(client, workspace, await client.get(policy), "inherit", "admit")
        ).status_code == 200
        async with asyncio.timeout(12):
            while True:
                event = db.events_committed
                (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
                if delivery["state"] == "delivered":
                    break
                await event.wait()
        messages = (await client.get(f"/api/v1/sessions/{delivery['session_id']}/messages")).json()[
            "items"
        ]
        user = [b["text"] for m in messages if m["role"] == "user" for b in m["content_blocks"]]
        assert user.count(note) == 1 and set(user) == {original, addition, note}
        assert all("NORTH_951" not in m for m in traffic if "Propose the outcomes" in m)
