"""Pending designated files remain bound to their actual sender, receiver and purpose."""

import asyncio
import json
from collections import Counter

import pytest

from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_directed_inputs import send
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.parametrize(
    "scenario", ["queued", "finished-during-planning", "different-recipient", "withdrawn"]
)
async def test_pending_file_is_shared_only_across_the_original_task_pair(tmp_path, scenario):
    names = ("Catalog", "Packing", "Audit")
    paths = [tmp_path / name / "project" for name in names]
    lines = [
        f'Inspect the {name} register in "{path}".' for name, path in zip(names, paths, strict=True)
    ]
    proposals = [
        dict(outcome=f"Review the {name} release", workspace_reference=str(p))
        for name, p in zip(names, paths, strict=True)
    ]
    checks = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(lines[:2])
    ]
    decisions, calls = [], Counter()
    first_request, return_file, planning, publish = (asyncio.Event() for _ in range(4))
    marker = "Original catalog entry 724"
    received = []
    streams = {}

    async def plan(prompt):
        decisions.append(prompt)
        if len(decisions) == 1:
            return dict(
                summary="Inspect the release",
                proposals=proposals[:2],
                source_assignments=checks,
                dependencies=[link(0, 1, "Catalog data")],
            )
        planning.set()
        await publish.wait()
        return dict(
            summary="Include the audit",
            proposals=proposals,
            source_assignments=[
                *checks,
                dict(input_revision=2, quote=lines[2], owner_index=2, participant_indices=[2]),
            ],
            dependencies=[link(0, 2 if scenario == "different-recipient" else 1, "Catalog data")],
        )

    def actions(side):
        if side == 0:
            yield ("write_file", {"path": "catalog.txt", "content": marker})
            name = "catalog.txt"
        elif side == 1:
            grants = yield ("list_handoffs", {})
            if scenario == "different-recipient":
                assert not grants["items"]
            else:
                (grant,) = grants["items"]
                data = yield ("read_handoff", {"handoff_id": grant["id"]})
                received.append((grant["id"], data["receipt_id"], data["text"]))
                assert data["text"] == marker
            name = "note.txt"
        else:
            name = "note.txt"
        yield ("read_file", {"path": name})
        proof = submission(paths=[name])
        proof["report"]["acceptance_items"][0].update(
            requirement=lines[side], evidence_kind="inspection"
        )
        yield ("submit_verification", proof)

    async def respond(body):
        text = json.dumps(body["messages"])
        (side,) = [i for i, row in enumerate(proposals) if row["outcome"] in text]
        calls[side] += 1
        if side == 2:
            assert marker not in text and "catalog.txt" not in text
        if side == 0 and calls[0] == 1:
            first_request.set()
            await return_file.wait()
        if side not in streams:
            streams[side] = actions(side)
            return tool_stream([next(streams[side])])
        reply = next(
            (m["content"] for m in reversed(body["messages"]) if m["role"] == "tool"), "{}"
        )
        try:
            return tool_stream([streams[side].send(json.loads(reply))])
        except StopIteration:
            return chat_stream()

    async with dispatch_service(
        tmp_path, proposals, planning_reply=plan, main_reply=respond, verification_requested=True
    ) as (app, client, *_):
        spaces = [await register(client, path, n) for n, path in zip(names, paths, strict=True)]
        for p in paths:
            (p / "note.txt").write_text("Local note", encoding="utf-8")
        policy = policy_url(spaces[0]["id"])
        if scenario != "finished-during-planning":
            assert (
                await change(client, spaces[0]["id"], await client.get(policy), "paused", "hold")
            ).status_code == 200
        epoch = await allow_dispatch(client)
        response = await client.post(
            ROOT + "/objectives",
            headers=key("start"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(lines[:2]),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    dict(
                        producer_workspace_id=spaces[0]["id"],
                        recipient_workspace_id=spaces[1]["id"],
                        path="catalog.txt",
                        required_result="Catalog data",
                    )
                ],
            },
        )
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        url = f"{ROOT}/objectives/{goal}"
        await wait_plan(client, goal, "proposed")
        initial = (await placements(client, goal))["items"]
        original = [t["work_item_id"] for t in initial]
        (first_input,) = (await client.get(url + "/inputs")).json()["items"]
        (rule,) = first_input["file_handoffs"]
        db = app.state.connections.business
        try:
            if scenario == "finished-during-planning":
                await asyncio.wait_for(first_request.wait(), 10)
            await send(client, goal, epoch, lines[2], "add-audit")
            await asyncio.wait_for(planning.wait(), 10)
            if scenario == "finished-during-planning":
                source = (await client.get(f"{ROOT}/tasks/{original[0]}")).json()
                return_file.set()
                await wait_status(client, source["run_id"], "succeeded", database=db)
            elif scenario == "withdrawn":
                withdrawn = await client.post(
                    f"{url}/file-handoffs/{rule['id']}/withdraw",
                    headers={**key("withdraw"), "If-Match": f'"{rule["version"]}"'},
                    json={"database_epoch": epoch},
                )
                assert withdrawn.status_code == 200, withdrawn.text
            publish.set()
            latest = await wait_plan(
                client, goal, "blocked" if scenario == "withdrawn" else "proposed"
            )
            history = (await client.get(url + "/inputs", params={"input_revision": 1})).json()[
                "items"
            ][0]
            (current_rule,) = history["file_handoffs"]
            if scenario == "withdrawn":
                assert (
                    latest["planning"]["reason"] == "coordination_source_changed"
                    and current_rule["status"] == "revoked"
                )
                assert not received and not (await client.get("/api/v1/sessions")).json()["items"]
                assert not (await client.get(url)).json().get("completion")
                return
            placed = (await placements(client, goal))["items"]
            if scenario == "different-recipient":
                assert current_rule["status"] == "superseded"
                return_file.set()
                assert (
                    await change(
                        client, spaces[0]["id"], await client.get(policy), "inherit", "release"
                    )
                ).status_code == 200
                async with asyncio.timeout(15):
                    while True:
                        changed = db.events_committed
                        source = (
                            await client.get(f"{ROOT}/tasks/{placed[0]['work_item_id']}")
                        ).json()
                        if source["activity"] == "execution_finished":
                            break
                        await changed.wait()
                assert (paths[0] / "catalog.txt").read_text(encoding="utf-8") == marker
                assert not calls[2]
                blocked = placed[2]
                pending = (
                    await client.get(f"{ROOT}/tasks/{blocked['work_item_id']}/dependencies")
                ).json()["items"]
                assert len(pending) == 1 and not pending[0].get("handoff")
                assert not received and not (await client.get(url)).json().get("completion")
                return
            assert (
                current_rule["status"] == "active"
                and [t["work_item_id"] for t in placed[:2]] == original
            )
            return_file.set()
            if scenario == "queued":
                assert (
                    await change(
                        client, spaces[0]["id"], await client.get(policy), "inherit", "unhold"
                    )
                ).status_code == 200
            async with asyncio.timeout(20):
                while True:
                    changed = db.events_committed
                    result = (await client.get(url)).json()
                    if result["closure"] == "completed":
                        break
                    await changed.wait()
            assert result["completion"]["outcome_count"] == 3
            producer = (await client.get(f"{ROOT}/tasks/{original[0]}")).json()
            audit = (await client.get(f"{ROOT}/tasks/{placed[2]['work_item_id']}")).json()
            assert (
                producer["run_permission"] == "workspace_full"
                and audit["run_permission"] == "workspace_readonly"
            )
            assert len(received) == 1 and received[0][2] == marker
            (actual,) = (await client.get(f"{ROOT}/tasks/{original[1]}/dependencies")).json()[
                "items"
            ]
            assert actual["state"] == "read" and actual["handoff"]["id"] == received[0][0]
            assert len((await client.get("/api/v1/sessions")).json()["items"]) == 3
        finally:
            publish.set()
            return_file.set()
