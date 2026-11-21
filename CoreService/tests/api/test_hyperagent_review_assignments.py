"""Automatic coordination assigns an uncovered user outcome and the native owner receives it."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_snapshot_continuation import answer


@pytest.mark.parametrize("when", ["running", "settled", "control_changed", "waiting_for_answer"])
async def test_decision_report_assigns_the_original_joint_outcome_to_its_real_owner(tmp_path, when):
    locations = [tmp_path / side / "project" for side in ("api", "page")]
    local = [f'For "{path}": check the local {path.parent.name}.' for path in locations]
    joint = "Save with the actual API and reopen the record from the page."
    task_names = ["Check the API locally", "Check the page locally"]
    plan = [
        dict(outcome=name, workspace_reference=str(path))
        for name, path in zip(task_names, locations, strict=True)
    ]
    claims = [
        dict(input_revision=1, quote=clause, owner_index=n, participant_indices=[n])
        for n, clause in enumerate(local)
    ]
    advice = {
        "summary": "The joint outcome needs an owner.",
        "next_steps": [],
        "source_numbers": [1],
    }
    report = "The integration acceptance owner is missing. Internal review note 417."
    review_started, release_review = asyncio.Event(), asyncio.Event()
    receiver_started, release_receiver = asyncio.Event(), asyncio.Event()
    sent_report = False

    async def reply(body):
        nonlocal sent_report
        prompt = body["messages"]
        if "Analyze the workspace reports" in str(prompt):
            review_started.set()
            await release_review.wait()
            data = json.loads("{" + prompt[-1]["content"].split("\n{", 1)[1])
            offer = data.get("assignment_options")
            if not offer:
                return json_stream(advice)
            gap = next(o for o in offer["outcomes"] if o["text"] == joint)
            people = {t["outcome"]: t["task_id"] for t in offer["work_items"]}
            return json_stream(
                {
                    **advice,
                    "source_numbers": data["required_sources"],
                    "assignments": [
                        {
                            "requirement_id": gap["id"],
                            "owner_task_id": people[task_names[1]],
                            "participant_task_ids": [people[n] for n in task_names],
                            "source_number": data["required_sources"][0],
                        }
                    ],
                }
            )
        if task_names[0] in str(prompt) and not sent_report:
            sent_report = True
            await receiver_started.wait()
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": report})]
            )
        if task_names[1] in str(prompt) and not receiver_started.is_set():
            receiver_started.set()
            if when == "waiting_for_answer":
                return tool_stream([("ask_user", {"prompt": "Which period should the page show?"})])
            await release_receiver.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plan, source_assignments=claims, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        for path in locations:
            await register(client, path, path.parent.name)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join([*local, joint]), "goal")
        try:
            rows = await dispatched(client, goal, 2)
            left, right = [next(t for t in rows if t["outcome"] == name) for name in task_names]
            await asyncio.wait_for(review_started.wait(), 10)
            await asyncio.wait_for(receiver_started.wait(), 10)
            check = f"{ROOT}/objectives/{goal}/requirements"
            before = (await client.get(check)).json()["items"]
            gap = next(r for r in before if r["text"] == joint)
            assert gap["state"] == "unassigned"
            if when == "settled":
                release_receiver.set()
                await wait_status(client, right["run_id"], "succeeded")
            if when == "control_changed":
                target = f"{ROOT}/tasks/{right['id']}"
                for action in ("pause", "resume"):
                    result = await change(client, target, action, epoch, action + "-recipient")
                    assert result.status_code == 202, result.text
            if when == "waiting_for_answer":
                await wait_status(client, right["run_id"], "waiting_input")
            source = (await client.get(f"{ROOT}/tasks/{left['id']}/reports")).json()["items"][0]
            url = f"{ROOT}/objectives/{goal}/reviews/{source['review_id']}"
            if when == "waiting_for_answer":
                ctx = f"{ROOT}/objectives/{goal}/context"
                history = await client.get(ctx, params={"decision_id": source["review_id"]})
                (first,) = history.json()["items"]
                listed = await client.get(f"{ctx}/{first['id']}/sources")
                facts = listed.json()["items"]
                original = "\n".join([*local, joint])
                requirement = next(
                    f for f in facts if f["kind"] == "requirement" and f["resource_id"] == gap["id"]
                )
                assert original[requirement["start_offset"] : requirement["end_offset"]] == joint
                assert requirement["available"] and requirement["included"]
                assert {
                    f["resource_id"] for f in facts if f["kind"] == "work_item" and f["available"]
                } == {left["id"], right["id"]}
                assert next(f["label"] for f in facts if f["resource_id"] == right["id"]) == (
                    "page \u00b7 Check the page locally"
                )
                native = f"/api/v1/runs/{right['run_id']}/questions"
                (before,) = (await client.get(native)).json()["items"]
                reset = await client.post(
                    ctx + "/clear",
                    headers={
                        "If-Match": history.headers["etag"],
                        "Idempotency-Key": "clear-pending-analysis",
                    },
                    json={"database_epoch": epoch},
                )
                assert reset.status_code == 200 and reset.json()["restarted_decisions"] == 1
                assert (await client.get(native)).json()["items"] == [before]
            release_review.set()
            async with asyncio.timeout(10):
                while True:
                    event = app.state.connections.business.events_committed
                    receipt = (await client.get(url)).json()
                    if receipt["status"] not in ("queued", "running"):
                        break
                    await event.wait()
            assigned = next(
                r for r in (await client.get(check)).json()["items"] if r["id"] == gap["id"]
            )
            if when == "control_changed":
                assert assigned["state"] == "unassigned", receipt
                assert receipt["reason"] == "assignment_scope_changed" and not receipt.get(
                    "assignments"
                )
                return
            assert assigned["owner_task_id"] == right["id"], receipt
            assert assigned["state"] == "joint_evidence_required" and not assigned.get("evidence")
            assert {p["task_id"] for p in assigned["participants"]} == {left["id"], right["id"]}
            assert receipt["assignments"][0]["requirement_id"] == gap["id"]
            if when == "waiting_for_answer":
                run = f"/api/v1/runs/{right['run_id']}"
                (question,) = (await client.get(run + "/questions")).json()["items"]
                assert question["status"] == "pending"
                assert not (await client.get(run + "/inputs")).json()["items"]
                answer_receipt = await answer(client, right["run_id"], question, "quarter-three")
        finally:
            release_review.set()
            release_receiver.set()
        async with asyncio.timeout(12):
            while True:
                event = app.state.connections.business.events_committed
                instructions = (
                    await client.get(f"{ROOT}/tasks/{right['id']}/instructions")
                ).json()["items"]
                if any(joint in entry["text"] for entry in instructions):
                    break
                await event.wait()
        owner = (await client.get(f"{ROOT}/tasks/{right['id']}")).json()
        await wait_status(client, owner["run_id"], "succeeded")
        if when == "waiting_for_answer":
            answers = (await client.get(run + "/inputs")).json()["items"]
            original_answer = next(item for item in answers if item["id"] == answer_receipt["id"])
            assert original_answer["status"] == "applied"
            assert original_answer["applied_generation"] == original_answer["expected_generation"]
        else:
            assert (owner["run_id"] == right["run_id"]) == (when == "running")
        assert (owner["development_id"], owner["session_id"]) == (
            right["development_id"],
            right["session_id"],
        )
        assert (await client.get(f"{ROOT}/tasks/{left['id']}")).json()["run_id"] == left["run_id"]
        messages = (await client.get(f"/api/v1/sessions/{right['session_id']}/messages")).json()[
            "items"
        ]
        quoted = [
            m
            for m in messages
            if m["role"] == "user" and any(b.get("text") == joint for b in m["content_blocks"])
        ]
        assert len(quoted) == 1 and gap["source_input_id"] in quoted[0]["source_ids"]
        assert report not in str(messages) and local[0] not in str(messages)
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"


@pytest.mark.parametrize("reservation", ["addressed", "explicit_no_recipient", "quoted_example"])
async def test_a_decision_cannot_forward_a_reserved_clause_or_partially_apply(
    tmp_path, reservation
):
    path = tmp_path / "ledger"
    local = f'For "{path}": verify the ledger.'
    eligible = "Verify the totals."
    private = (
        "For HyperAgent: retain the reconciliation note here."
        if reservation == "addressed"
        else "Retain the reconciliation note here."
    )
    excluded_lines = ["~~~text", private, "~~~"] if reservation == "quoted_example" else [private]
    original = "\n".join([local, eligible, *excluded_lines])
    sent_report = False
    reviewed = asyncio.Event()

    async def reply(body):
        nonlocal sent_report
        messages = body["messages"]
        if "Analyze the workspace reports" in str(messages):
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            options = data["assignment_options"]
            owner = options["work_items"][0]["task_id"]
            proposals = [
                {
                    "requirement_id": gap["id"],
                    "owner_task_id": owner,
                    "participant_task_ids": [owner],
                    "source_number": data["required_sources"][0],
                }
                for gap in options["outcomes"]
                if gap["text"] in (eligible, private)
            ]
            if reservation != "addressed" and len(proposals) == 1:
                root = proposals[0]["requirement_id"].split(":")[0]
                offset = original.index(private)
                proposals.append(
                    {
                        **proposals[0],
                        "requirement_id": f"{root}:{offset}:{offset + len(private)}",
                    }
                )
            reviewed.set()
            return json_stream(
                {
                    "summary": "Review both clauses.",
                    "next_steps": [],
                    "source_numbers": data["required_sources"],
                    "assignments": proposals,
                }
            )
        if not sent_report:
            sent_report = True
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {"kind": "needs_decision", "summary": "Assign the checks."},
                    )
                ]
            )
        return chat_stream()

    plan = [{"workspace_reference": str(path), "outcome": "Check the ledger"}]
    claims = [{"input_revision": 1, "quote": local, "owner_index": 0, "participant_indices": [0]}]
    if reservation == "explicit_no_recipient":
        claims.append(
            {"input_revision": 1, "quote": private, "owner_index": None, "participant_indices": []}
        )
    async with dispatch_service(tmp_path, plan, source_assignments=claims, main_reply=reply) as (
        app,
        client,
        *_,
    ):
        await register(client, path)
        goal = await accepted(client, await allow_dispatch(client), original, "ledger")
        (task,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(reviewed.wait(), 10)
        (report,) = (await client.get(f"{ROOT}/tasks/{task['id']}/reports")).json()["items"]
        async with asyncio.timeout(10):
            while True:
                event = app.state.connections.business.events_committed
                receipt = (
                    await client.get(f"{ROOT}/objectives/{goal}/reviews/{report['review_id']}")
                ).json()
                if receipt["status"] not in ("queued", "running"):
                    break
                await event.wait()
        expected = (
            "source_receiver_mismatch"
            if reservation == "addressed"
            else "invalid_acceptance_assignment"
        )
        assert receipt["status"] == "blocked" and receipt["reason"] == expected, receipt
        assert not receipt.get("assignments")
        obligations = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert {r["text"] for r in obligations if r["state"] == "unassigned"} == {
            eligible,
            *excluded_lines,
        }
        messages = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()[
            "items"
        ]
        assert private not in str(messages) and eligible not in str(messages)


async def test_a_queued_owner_receives_the_new_outcome_on_its_first_turn(tmp_path):
    paths = [tmp_path / side / "project" for side in ("warehouse", "catalog")]
    titles = ["Count the shelves", "Verify the listings"]
    local = [f'For "{path}": {title}.' for path, title in zip(paths, titles, strict=True)]
    missing = "Verify the shared inventory total."
    plan = [
        {"workspace_reference": str(path), "outcome": title}
        for path, title in zip(paths, titles, strict=True)
    ]
    claims = [
        {"input_revision": 1, "quote": quote, "owner_index": n, "participant_indices": [n]}
        for n, quote in enumerate(local)
    ]
    first_started, allow_report, finish_first = asyncio.Event(), asyncio.Event(), asyncio.Event()
    requested = False
    owner = ""

    async def respond(body):
        nonlocal requested
        prompts = body["messages"]
        if "Analyze the workspace reports" in str(prompts):
            data = json.loads("{" + prompts[-1]["content"].split("\n{", 1)[1])
            options = data["assignment_options"]
            (gap,) = options["outcomes"]
            source = data["required_sources"][0]
            return json_stream(
                {
                    "summary": "Allocate the joint check.",
                    "next_steps": [],
                    "source_numbers": [source],
                    "assignments": [
                        {
                            "requirement_id": gap["id"],
                            "owner_task_id": owner,
                            "participant_task_ids": [t["task_id"] for t in options["work_items"]],
                            "source_number": source,
                        }
                    ],
                }
            )
        if not requested:
            requested = True
            first_started.set()
            await allow_report.wait()
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {"kind": "needs_decision", "summary": "Assign inventory verification."},
                    )
                ]
            )
        await finish_first.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plan, source_assignments=claims, main_reply=respond) as (
        app,
        client,
        *_,
    ):
        for path in paths:
            await register(client, path)
        goal = await accepted(
            client,
            await allow_dispatch(client, window=1),
            "\n".join([*local, missing]),
            "inventory",
        )
        try:
            await asyncio.wait_for(first_started.wait(), 10)
            rows = await task_rows(client, goal)
            assert len(rows) == 2
            (waiting,) = [r for r in rows if r["state"] != "dispatched"]
            owner = waiting["id"]
            allow_report.set()
            async with asyncio.timeout(10):
                while True:
                    changed = app.state.connections.business.events_committed
                    result = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()[
                        "items"
                    ][-1]
                    if result["owner_task_id"] == owner:
                        break
                    await changed.wait()
            assert result["state"] == "joint_evidence_required"
            assert not (await client.get(f"{ROOT}/tasks/{owner}")).json()["session_id"]
        finally:
            allow_report.set()
            finish_first.set()
        bound = next(r for r in await dispatched(client, goal, 2) if r["id"] == owner)
        await wait_status(client, bound["run_id"], "succeeded")
        history = (await client.get(f"/api/v1/sessions/{bound['session_id']}/messages")).json()[
            "items"
        ]
        user = [m for m in history if m["role"] == "user"]
        assert len(user) == 1 and missing in [b.get("text") for b in user[0]["content_blocks"]]
