"""A workspace decision can transfer an existing acceptance duty within the original team."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_snapshot_continuation import answer


@pytest.mark.parametrize("choice", ["participant", "outsider", "unchanged", "unrelated_report"])
async def test_transfer_checks_the_existing_owner_and_delivers_only_the_joint_duty(
    tmp_path, choice
):
    names = ["Ledger", "Reader", "Archive"]
    paths = [tmp_path / name / "project" for name in names]
    plans = [
        {"outcome": f"Check {n}", "workspace_reference": str(p)}
        for n, p in zip(names, paths, strict=True)
    ]
    private = [f'For "{p}": verify the local {n}.' for n, p in zip(names, paths, strict=True)]
    joint = "Reopen the posted entry and compare its stable identifier."
    claims = [
        {"input_revision": 1, "quote": clause, "owner_index": i, "participant_indices": [i]}
        for i, clause in enumerate(private)
    ]
    claims.append(
        {"input_revision": 1, "quote": joint, "owner_index": 0, "participant_indices": [0, 1]}
    )
    started, proceed = asyncio.Event(), asyncio.Event()
    previous_owner_can_continue = asyncio.Event()
    report_sent = False
    checked_after_report = False
    offered = {}
    task_ids = []
    reporter = 2 if choice == "unrelated_report" else 0

    async def reply(body):
        nonlocal report_sent, checked_after_report
        messages = body["messages"]
        if "Analyze the workspace reports" in str(messages):
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            offered.update(data.get("assignment_options", {}))
            started.set()
            await proceed.wait()
            required = data["required_sources"]
            result = {
                "summary": "The Reader can take the integration check.",
                "next_steps": [],
                "source_numbers": required,
            }
            if clause := next((o for o in offered.get("outcomes", []) if o["text"] == joint), None):
                members = task_ids[:2] if choice != "outsider" else task_ids
                selected = {"participant": 1, "outsider": 2, "unchanged": 0, "unrelated_report": 1}[
                    choice
                ]
                result["assignments"] = [
                    {
                        "requirement_id": clause["id"],
                        "owner_task_id": task_ids[selected],
                        "participant_task_ids": members,
                        "source_number": required[0],
                    }
                ]
            return json_stream(result)
        if plans[reporter]["outcome"] in str(messages) and not report_sent:
            report_sent = True
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {
                            "kind": "needs_decision",
                            "summary": "Please transfer joint acceptance to the Reader.",
                        },
                    )
                ]
            )
        if (
            choice == "participant"
            and plans[0]["outcome"] in str(messages)
            and not checked_after_report
        ):
            checked_after_report = True
            await previous_owner_can_continue.wait()
            return tool_stream([("list_directory", {})])
        return chat_stream()

    async with dispatch_service(tmp_path, plans, source_assignments=claims, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        for name, path in zip(names, paths, strict=True):
            await register(client, path, name)
        goal = await accepted(
            client, await allow_dispatch(client), "\n".join([*private, joint]), "goal"
        )
        try:
            await asyncio.wait_for(started.wait(), 10)
            rows = await dispatched(client, goal, 3)
            tasks = [next(r for r in rows if r["outcome"] == p["outcome"]) for p in plans]
            task_ids.extend(t["id"] for t in tasks)
            before = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
            original = next(item for item in before if item["text"] == joint)
            assert original["owner_task_id"] == task_ids[0]
            (report,) = (await client.get(f"{ROOT}/tasks/{task_ids[reporter]}/reports")).json()[
                "items"
            ]
            review = f"{ROOT}/objectives/{goal}/reviews/{report['review_id']}"
        finally:
            proceed.set()
        try:
            async with asyncio.timeout(10):
                while True:
                    event = app.state.connections.business.events_committed
                    receipt = (await client.get(review)).json()
                    if receipt["status"] not in ("queued", "running"):
                        break
                    await event.wait()
        finally:
            previous_owner_can_continue.set()
        candidate = next((o for o in offered.get("outcomes", []) if o["text"] == joint), None)
        after = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        current = next(item for item in after if item["id"] == original["id"])
        if choice == "unrelated_report":
            assert candidate is None and not receipt.get("assignments")
            assert original == current
            return
        assert candidate and candidate["current_owner_task_id"] == task_ids[0]
        assert set(candidate["previous_participants"]) == set(task_ids[:2])
        assert {t["task_id"] for t in offered["work_items"]} == set(task_ids[:2])
        assert all(o["text"] not in private for o in offered["outcomes"])
        if choice != "participant":
            assert receipt["reason"] == "invalid_acceptance_assignment" and not receipt.get(
                "assignments"
            )
            assert current == original
            return
        assert (
            current["owner_task_id"] == task_ids[1]
            and current["state"] == "joint_evidence_required"
        )
        assert {p["task_id"] for p in current["participants"]} == set(task_ids[:2])
        (transfer,) = receipt["assignments"]
        assert transfer["previous_owner"]["task_id"] == task_ids[0]
        assert transfer["previous_owner"]["workspace_name"] == names[0]
        assert (
            transfer["owner_task_id"] == task_ids[1]
            and transfer["source_report_id"] == report["id"]
        )
        async with asyncio.timeout(10):
            while True:
                event = app.state.connections.business.events_committed
                instructions = (
                    await client.get(f"{ROOT}/tasks/{task_ids[1]}/instructions")
                ).json()["items"]
                received = [r for r in instructions if "newly assigned" in r["text"]]
                if received:
                    break
                await event.wait()
        assert (
            len(received) == 1
            and joint in received[0]["text"]
            and private[0] not in received[0]["text"]
        )
        assert (await client.get(f"{ROOT}/tasks/{task_ids[0]}")).json()["run_id"] == tasks[0][
            "run_id"
        ]
        await wait_status(client, tasks[0]["run_id"], "succeeded")
        former = (await client.get(f"{ROOT}/tasks/{task_ids[0]}/instructions")).json()["items"]
        changes = [r for r in former if "another participant now owns" in r["text"].lower()]
        assert len(changes) == 1 and joint in changes[0]["text"]
        assert private[1] not in changes[0]["text"]
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"


async def test_a_duty_returning_to_a_waiting_owner_is_delivered_once_under_the_latest_decision(
    tmp_path,
):
    paths = [tmp_path / side / "project" for side in ("sender", "receiver")]
    names = ["Check source entries", "Check displayed entries"]
    plans = [
        dict(outcome=name, workspace_reference=str(path))
        for name, path in zip(names, paths, strict=True)
    ]
    local = [f'For "{path}": verify its entries.' for path in paths]
    joint = ["Match the immutable record identifier.", "Compare the original shipment date."]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(local)
    ] + [
        dict(input_revision=1, quote=text, owner_index=None, participant_indices=[0, 1])
        for text in joint
    ]
    go = [asyncio.Event() for _ in range(3)]
    finish, asked = asyncio.Event(), False
    reports = []
    task_ids = []

    async def reply(body):
        nonlocal asked
        messages = body["messages"]
        if "Analyze the workspace reports" in str(messages):
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            options = data["assignment_options"]["outcomes"]
            number = data["required_sources"][0]
            original = next(r["fact"] for r in data["reports"] if r["number"] == number)
            step = next(i for i in range(3) if f"Decision {i}." in original)
            choices = [
                dict(
                    requirement_id=outcome["id"],
                    owner_task_id=task_ids[0 if step == 1 else 1],
                    participant_task_ids=task_ids,
                    source_number=number,
                )
                for outcome in options
                if outcome["text"] in (joint if step == 0 else joint[:1])
            ]
            return json_stream(
                dict(
                    summary="Update the joint duties.",
                    next_steps=[],
                    source_numbers=[number],
                    assignments=choices,
                )
            )
        if names[0] in str(messages):
            if len(reports) < 3:
                step = len(reports)
                await go[step].wait()
                reports.append(step)
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {"kind": "needs_decision", "summary": f"Decision {step}."},
                        )
                    ]
                )
            await finish.wait()
        elif not asked:
            asked = True
            return tool_stream([("ask_user", {"prompt": "Which year should be displayed?"})])
        return chat_stream()

    async with dispatch_service(tmp_path, plans, source_assignments=claims, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        for path in paths:
            await register(client, path)
        goal = await accepted(
            client, await allow_dispatch(client), "\n".join([*local, *joint]), "transfer-back"
        )
        try:
            rows = await dispatched(client, goal, 2)
            sender, receiver = [next(r for r in rows if r["outcome"] == name) for name in names]
            task_ids.extend((sender["id"], receiver["id"]))
            run = f"/api/v1/runs/{receiver['run_id']}"
            await wait_status(client, receiver["run_id"], "waiting_input")
            (question,) = (await client.get(run + "/questions")).json()["items"]
            for step in range(3):
                go[step].set()
                async with asyncio.timeout(10):
                    while True:
                        event = app.state.connections.business.events_committed
                        items = (await client.get(f"{ROOT}/tasks/{sender['id']}/reports")).json()[
                            "items"
                        ]
                        source = next(
                            (s for s in items if s["summary"] == f"Decision {step}."), None
                        )
                        if source:
                            receipt = (
                                await client.get(
                                    f"{ROOT}/objectives/{goal}/reviews/{source['review_id']}"
                                )
                            ).json()
                            if receipt["status"] not in ("queued", "running"):
                                assert len(receipt.get("assignments", [])) == (
                                    2 if step == 0 else 1
                                ), receipt
                                break
                        await event.wait()
            assert (await client.get(run + "/questions")).json()["items"] == [question]
            await answer(client, receiver["run_id"], question, "2026")
            async with asyncio.timeout(12):
                while True:
                    event = app.state.connections.business.events_committed
                    instructions = (
                        await client.get(f"{ROOT}/tasks/{receiver['id']}/instructions")
                    ).json()["items"]
                    received = [
                        row["text"] for row in instructions if "newly assigned" in row["text"]
                    ]
                    if len(received) >= 2:
                        break
                    await event.wait()
            assert len(received) == 2
            assert sorted([j for j in joint if j in entry] for entry in received) == sorted(
                [j] for j in joint
            )
            assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
        finally:
            for gate in go:
                gate.set()
            finish.set()
