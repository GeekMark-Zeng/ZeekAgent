"""The original native execution may fulfill a new dependency while it is still running."""

import asyncio
import json

from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_review_dependencies import prerequisites, wait_review, work_item
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream


async def test_original_run_can_adopt_and_verify_the_new_file_without_a_second_run(tmp_path):
    names = ["Baseline", "Revision", "Report"]
    paths = [tmp_path / n / "project" for n in names]
    outcomes = ["Publish baseline content", "Publish edition content", "Verify the combined report"]
    original = [f'For "{p}": {o}.' for p, o in zip(paths, outcomes, strict=True)]
    proposals = [
        dict(workspace_reference=str(p), outcome=o) for p, o in zip(paths, outcomes, strict=True)
    ]
    claims = [
        dict(input_revision=1, quote=o, owner_index=i, participant_indices=[i])
        for i, o in enumerate(original)
    ]
    receiver, publish, consume = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = [0, 0, 0]
    files = ["base.txt", "edition.txt", "report.txt"]

    async def respond(body):
        messages = body["messages"]
        prompt = str(messages)
        if "Analyze the workspace reports" in prompt:
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            (option,) = data["dependency_options"]
            required = data["required_sources"]
            return json_stream(
                {
                    "summary": "Add the missing edition.",
                    "source_numbers": required,
                    "next_steps": [],
                    "dependency_changes": [
                        {"option_id": option["id"], "source_number": required[0]}
                    ],
                }
            )
        side = next(n for n, title in enumerate(outcomes) if title in prompt)
        calls[side] += 1
        step = calls[side]
        if side == 1:
            if step == 1:
                await receiver.wait()
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {
                                "kind": "needs_decision",
                                "summary": "The report needs my edition file.",
                            },
                        )
                    ]
                )
            await publish.wait()
            step -= 1
        if side == 2:
            if step == 1:
                receiver.set()
                await consume.wait()
                return tool_stream([("list_handoffs", {})])
            replies = [m["content"] for m in messages if m["role"] == "tool"]
            if step == 2:
                items = json.loads(replies[-1])["items"]
                assert {r["path"] for r in items} == set(files[:2])
                return tool_stream([("read_handoff", {"handoff_id": r["id"]}) for r in items])
            if step == 3:
                assert {json.loads(r)["text"] for r in replies[-2:]} == {"Baseline", "Revision"}
            step -= 2
        if step == 1:
            return tool_stream([("write_file", {"path": files[side], "content": names[side]})])
        if step == 2:
            return tool_stream([("read_file", {"path": files[side]})])
        if step == 3:
            formal = submission(paths=[files[side]])
            formal["report"]["acceptance_items"][0].update(
                requirement=original[side], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", formal)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=[link(0, 2, "Baseline")],
        source_assignments=claims,
        main_reply=respond,
    ) as (app, client, *_):
        spaces = [await register(client, p, n) for p, n in zip(paths, names, strict=True)]
        result = await client.post(
            ROOT + "/objectives",
            headers=key("in-flight"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": "\n".join(original),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[i]["id"],
                        "recipient_workspace_id": spaces[2]["id"],
                        "path": files[i],
                        "required_result": names[i],
                    }
                    for i in range(2)
                ],
            },
        )
        assert result.status_code == 202, result.text
        goal = result.json()["objective_id"]
        try:
            await asyncio.wait_for(receiver.wait(), 30)
            rows = {r["outcome"]: r for r in (await tasks(client, goal))["items"]}
            recipient = rows[outcomes[2]]["id"]
            first = await work_item(client, recipient)
            source = rows[outcomes[1]]["id"]
            async with asyncio.timeout(20):
                while True:
                    event = app.state.connections.business.events_committed
                    reports = (await client.get(f"{ROOT}/tasks/{source}/reports")).json()["items"]
                    if reports and reports[0].get("review_id"):
                        break
                    await event.wait()
            receipt = await wait_review(
                app, client, f"{ROOT}/objectives/{goal}/reviews/{reports[0]['review_id']}"
            )
            assert len(receipt["dependency_changes"]) == 1, receipt
            publish.set()
            async with asyncio.timeout(25):
                while True:
                    event = app.state.connections.business.events_committed
                    edges = await prerequisites(client, recipient)
                    if len(edges) == 2 and all(edge["state"] == "available" for edge in edges):
                        break
                    await event.wait()
            consume.set()
            await wait_status(client, first["run_id"], "succeeded")
            completed = (await client.get(f"{ROOT}/objectives/{goal}")).json()
            assert (
                completed["closure"] == "completed"
                and completed["completion"]["outcome_count"] == 3
            ), completed
            final = await work_item(client, recipient)
            assert final["activity"] == "execution_finished" and final["run_id"] == first["run_id"]
            received = (await client.get(f"{ROOT}/tasks/{recipient}/instructions")).json()["items"]
            assert len(received) == 1 and all(
                r["state"] == "read" for r in await prerequisites(client, recipient)
            )
        finally:
            publish.set()
            consume.set()
            receiver.set()
