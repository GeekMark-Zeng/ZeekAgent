"""A new prerequisite fences earlier grants even when the verified output bytes stay identical."""

import asyncio
import json

import pytest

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


@pytest.mark.parametrize("path_state", ["unchanged", "removed", "different-content"])
async def test_revalidation_can_forward_an_unchanged_designated_path_only_if_it_still_exists(
    tmp_path, path_state
):
    paths = [tmp_path / n / "project" for n in ("guide", "service", "consumer")]
    names = [
        "Supply the reference edition",
        "Deliver a stable service file",
        "Validate the service content",
    ]
    original = [f'For "{p}": {o}.' for p, o in zip(paths, names, strict=True)]
    plans = [dict(workspace_reference=str(p), outcome=o) for p, o in zip(paths, names, strict=True)]
    claims = [
        dict(input_revision=1, quote=t, owner_index=i, participant_indices=[i])
        for i, t in enumerate(original)
    ]
    may_report, may_write = asyncio.Event(), asyncio.Event()
    counts = {}
    observed = []

    async def reply(body):
        messages = body["messages"]
        prompt = str(messages)
        if "Analyze the workspace reports" in prompt:
            data = json.loads("{" + messages[-1]["content"].split("\n{", 1)[1])
            refs = data["required_sources"]
            (choice,) = data["dependency_options"]
            return json_stream(
                {
                    "summary": "Validate the service against the edition.",
                    "next_steps": [],
                    "source_numbers": refs,
                    "dependency_changes": [{"option_id": choice["id"], "source_number": refs[0]}],
                }
            )
        side = next(i for i, n in enumerate(names) if n in prompt)
        fresh = "Revalidate this delivery" in prompt
        state = side, fresh
        step = counts[state] = counts.get(state, 0) + 1
        last = next((m["content"] for m in reversed(messages) if m["role"] == "tool"), "{}")
        if side == 0:
            if step == 1:
                await may_report.wait()
                return tool_stream(
                    [
                        (
                            "report_to_coordinator",
                            {
                                "kind": "needs_decision",
                                "summary": "The service needs my designated edition.",
                            },
                        )
                    ]
                )
            await may_write.wait()
            step -= 1
        if side == 2 or side == 1 and fresh:
            if step == 1:
                return tool_stream([("list_handoffs", {})])
            if step == 2:
                (grant,) = json.loads(last)["items"]
                observed.append((side, grant["publication_version"], grant["digest"]))
                return tool_stream([("read_handoff", {"handoff_id": grant["id"]})])
            if step == 3:
                assert json.loads(last)["text"] == ("stable bytes" if side == 2 else "edition")
            step -= 2
        if side == 1 and fresh:
            subject = "sibling.txt" if path_state == "removed" else "service.txt"
            if step == 1:
                return tool_stream([("read_file", {"path": subject})])
            if step == 2:
                assert json.loads(last)["text"] == (
                    "local revision" if path_state == "different-content" else "stable bytes"
                )
                return tool_stream(
                    [("write_file", {"path": "check.txt", "content": "Checked current edition"})]
                )
            if step == 3:
                return tool_stream([("read_file", {"path": "check.txt"})])
            checked = ["check.txt", subject]
            step -= 1
        else:
            path = ["edition.txt", "service.txt", "accepted-new.txt" if fresh else "accepted.txt"][
                side
            ]
            checked = [path, "sibling.txt"] if side == 1 else [path]
            if step == 1:
                content = ["edition", "stable bytes", "checked"][side]
                ops = [("write_file", {"path": path, "content": content})]
                if side == 1:
                    ops.append(("write_file", {"path": "sibling.txt", "content": content}))
                return tool_stream(ops)
            if step == 2:
                return tool_stream([("read_file", {"path": p}) for p in checked])
        if step == 3:
            formal = submission(paths=checked)
            formal["report"]["acceptance_items"][0].update(
                requirement=original[side], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", formal)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        plans,
        dependencies=[link(1, 2, "Service")],
        source_assignments=claims,
        main_reply=reply,
    ) as (app, client, *_):
        spaces = [await register(client, p, p.parent.name) for p in paths]
        result = await client.post(
            ROOT + "/objectives",
            headers=key("republish"),
            json={
                "text": "\n".join(original),
                "database_epoch": await allow_dispatch(client),
                "execution_settings": {"permission_level": "workspace_full"},
                "file_handoffs": [
                    {
                        "producer_workspace_id": spaces[i]["id"],
                        "recipient_workspace_id": spaces[i + 1]["id"],
                        "path": p,
                        "required_result": r,
                    }
                    for i, (p, r) in enumerate(
                        [("edition.txt", "Edition"), ("service.txt", "Service")]
                    )
                ],
            },
        )
        assert result.status_code == 202, result.text
        goal = result.json()["objective_id"]
        try:
            async with asyncio.timeout(45):
                while True:
                    event = app.state.connections.business.events_committed
                    rows = {r["outcome"]: r for r in (await tasks(client, goal))["items"]}
                    if rows.get(names[2], {}).get("activity") == "execution_finished":
                        break
                    await event.wait()
            supplier, service, page = [rows[n]["id"] for n in names]
            before = [await work_item(client, item) for item in (service, page)]
            (old,) = await prerequisites(client, page)
            assert old["state"] == "read"

            def source_url(reference):
                return f"{ROOT}/tasks/{page}/handoffs/{reference['handoff']['id']}/source"

            may_report.set()
            async with asyncio.timeout(20):
                while True:
                    event = app.state.connections.business.events_committed
                    reports = (await client.get(f"{ROOT}/tasks/{supplier}/reports")).json()["items"]
                    if reports and reports[0].get("review_id"):
                        break
                    await event.wait()
            receipt = await wait_review(
                app, client, f"{ROOT}/objectives/{goal}/reviews/{reports[0]['review_id']}"
            )
            assert len(receipt["dependency_changes"]) == 1, receipt
            (stale,) = await prerequisites(client, page)
            assert stale["state"] == "review_required" and not stale.get("handoff")
            assert (
                await client.get(source_url(old), params={"objective_id": goal})
            ).status_code == 404
            assert (await work_item(client, page))["run_id"] == before[1]["run_id"]
            # The user may change the real project while its managed work item is settled.
            if path_state == "removed":
                (paths[1] / "service.txt").unlink()
            elif path_state == "different-content":
                (paths[1] / "service.txt").write_text("local revision", encoding="utf-8")
            assert (paths[1] / "sibling.txt").read_text(encoding="utf-8") == "stable bytes"
            may_write.set()
            async with asyncio.timeout(40):
                while True:
                    event = app.state.connections.business.events_committed
                    now = await work_item(client, service)
                    if (
                        now["run_id"] != before[0]["run_id"]
                        and now["activity"] == "execution_finished"
                    ):
                        break
                    await event.wait()
            assert now["session_id"] == before[0]["session_id"]
            (current,) = await prerequisites(client, page)
            assert now["execution"]["delivery"]["verification_status"] == "completed", now[
                "execution"
            ]
            if path_state != "unchanged":
                assert current["state"] == "review_required" and not current.get("handoff")
                assert (await work_item(client, page))["run_id"] == before[1]["run_id"]
                assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
                return
            assert (
                current["handoff"]["publication_version"]
                == old["handoff"]["publication_version"] + 1
            ), current
            assert (
                current["handoff"]["digest"] == old["handoff"]["digest"]
                and current["handoff"]["id"] != old["handoff"]["id"]
            )
            source = await client.get(source_url(current), params={"objective_id": goal})
            assert source.status_code == 200, source.text
            assert source.json()["revalidated"] and source.json()["run_id"] == now["run_id"]
            assert source.json()["message_id"] == now["execution"]["delivery"]["message_id"]
            preview = await client.get(
                f"/api/v1/runs/{now['run_id']}/change-diff",
                params={
                    "path": "service.txt",
                    "delivery_message_id": source.json()["message_id"],
                    "view": "after",
                },
            )
            assert preview.status_code == 200, preview.text
            assert [row["content"] for row in preview.json()["page"]["rows"]] == ["stable bytes"]
            async with asyncio.timeout(30):
                while True:
                    event = app.state.connections.business.events_committed
                    final = await work_item(client, page)
                    if final["run_id"] and final["run_id"] != before[1]["run_id"]:
                        break
                    await event.wait()
            await wait_status(
                client, final["run_id"], "succeeded", database=app.state.connections.business
            )
            assert final["session_id"] == before[1]["session_id"]
            assert [r[1] for r in observed if r[0] == 2] == [1, 2]
            assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "completed"
        finally:
            may_report.set()
            may_write.set()
