"""Only an explicit user declaration may remove an outcome from the completion gate."""

import asyncio
import json
from collections import Counter

import httpx2
import pytest

from tests.api.test_hyperagent_delivery_summary import deliveries
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, planner, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change as control_task
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream


async def test_verified_required_work_closes_with_the_original_unassigned_optional_outcome(
    tmp_path,
):
    optional = "Optional: add a printable release cover."
    async with deliveries(tmp_path, extra_line=optional) as (_, client, goal, _, work, _, _, _):
        for task in work:
            await wait_status(client, task["run_id"], "succeeded")
        path = f"{ROOT}/objectives/{goal}"
        detail = (await client.get(path)).json()
        assert detail["unassigned_required"] == 0
        assert detail["closure"] == "completed"
        notice = detail["completion"]
        assert notice["outcome_count"] == 2 and notice["unverified_optional_count"] == 1
        checklist = (await client.get(path + "/requirements")).json()["items"]
        assert [item.get("required", True) for item in checklist] == [True, True, False]
        assert checklist[-1]["text"] == optional and checklist[-1]["state"] == "unassigned"
        outcomes = (await client.get(path + f"/deliveries/{notice['id']}/outcomes")).json()["items"]
        assert [row["state"] for row in outcomes] == [
            "local_verified",
            "local_verified",
            "optional_not_delivered",
        ]
        assert outcomes[-1] == {
            "id": checklist[-1]["id"],
            "requirement": optional,
            "required": False,
            "state": "optional_not_delivered",
        }


async def test_only_the_users_optional_clause_keeps_its_identity_when_the_plan_quotes_its_body(
    tmp_path,
):
    nice = "\u53ef\u9009\uff1a" + "\u6dfb\u52a0\u5c01\u9762" * 32 + "\u3002"
    mandatory = "\u5fc5\u987b\u4fdd\u7559\u539f\u59cb\u8bb0\u5f55\u3002"
    example = "> Optional: the quoted example is not an instruction to skip verification."
    # Put the end of the clause on the next source page without padding the quoted work.
    preface = "Record the reference " + "x" * 960 + "."
    request = preface + "\n" + nice + mandatory + "\n" + example
    sources = [
        {
            "input_revision": 1,
            "quote": nice[3:-1],
            "owner_index": 0,
            "participant_indices": [0],
        }
    ]
    async with planner(tmp_path, source_assignments=sources) as (_, client, _, entered, release):
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, request, "preserve-scope")
        await asyncio.wait_for(entered.wait(), 8)
        path = f"{ROOT}/objectives/{goal}"
        first = (await client.get(path + "/requirements")).json()["items"]
        assert [(r["text"], r.get("required", True)) for r in first] == [
            (preface, True),
            (nice, False),
            (mandatory, True),
            (example, True),
        ]
        release.set()
        await wait_plan(client, goal, "proposed")
        rows = (await client.get(path + "/requirements")).json()["items"]
        assert [(r["text"], r.get("required", True)) for r in rows] == [
            (preface, True),
            (nice, False),
            (mandatory, True),
            (example, True),
        ]
        assert {row["id"] for row in rows if row.get("required", True)} == {
            r["id"] for r in first if r.get("required", True)
        }
        updated = await client.post(
            path + "/inputs",
            headers=key("another-required"),
            json={"database_epoch": epoch, "text": "Also verify the shipping date."},
        )
        assert updated.status_code == 202
        assert (await client.get(path)).json()["closure"] == "open"


@pytest.mark.parametrize("failure", [False, True], ids=["verified-extra", "failed-extra"])
async def test_settling_the_last_optional_run_publishes_one_versioned_delivery(tmp_path, failure):
    spaces = [tmp_path / name / "project" for name in ("North", "Cover")]
    outcomes = ["Inspect the north release", "Inspect the extra cover"]
    original = [
        f'Check the note in "{spaces[0]}".',
        f'Optional: inspect the cover in "{spaces[1]}".',
    ]
    plan = [
        dict(outcome=name, workspace_reference=str(path))
        for name, path in zip(outcomes, spaces, strict=True)
    ]
    owners = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(original)
    ]
    started, release = asyncio.Event(), asyncio.Event()
    calls = Counter()

    async def reply(body):
        i = int(outcomes[1] in json.dumps(body["messages"]))
        calls[i] += 1
        if calls[i] == 1:
            if i == 1:
                started.set()
                await release.wait()
                if failure:
                    return httpx2.Response(400, json={"error": {"message": "Cover unavailable"}})
            return tool_stream([("read_file", {"path": "note.txt"})])
        if calls[i] == 2:
            proof = submission(paths=["note.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=original[i], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        plan,
        source_assignments=owners,
        main_reply=reply,
        verification_requested=True,
    ) as (_, client, *_):
        registered = []
        for space in spaces:
            registered.append(await register(client, space, space.parent.name))
            (space / "note.txt").write_text("Released", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(original), "release")
        path = f"{ROOT}/objectives/{goal}"
        try:
            items = {r["outcome"]: r for r in await dispatched(client, goal, 2)}
            await asyncio.wait_for(started.wait(), 8)
            await wait_status(client, items[outcomes[0]]["run_id"], "succeeded")
            active = (await client.get(path)).json()
            assert active["closure"] == "open" and not active.get("completion")
        finally:
            release.set()
        await wait_status(
            client, items[outcomes[1]]["run_id"], "failed" if failure else "succeeded"
        )
        final = (await client.get(path)).json()
        assert final["closure"] == "completed", final
        notice = final["completion"]
        assert notice["outcome_count"] == (1 if failure else 2)
        assert notice.get("unverified_optional_count", 0) == int(failure)
        url = path + f"/deliveries/{notice['id']}/outcomes"
        extra = (await client.get(url)).json()["items"][1]
        assert extra["required"] is False
        assert extra["state"] == ("optional_not_delivered" if failure else "local_verified")
        assert ("reply" in extra) == (not failure)
        if not failure:
            workspace = "/api/v1/workspaces/" + registered[1]["id"]
            version = (await client.get(workspace)).headers["etag"]
            archived = await client.patch(
                workspace, json={"archived": True}, headers={"If-Match": version}
            )
            assert archived.status_code == 200, archived.text
            assert (await client.get(path)).json()["completion"]["id"] == notice["id"]
            assert (await client.get(url)).json()["items"][1]["state"] == "evidence_stale"
        history = (await client.get(path + "/inputs")).json()["items"]
        assert history[0]["completions"] == [notice]


@pytest.mark.parametrize(
    "needed", [True, False], ids=["transitive-prerequisite", "independent-extra"]
)
async def test_unresolved_optional_workspace_counts_when_its_file_is_needed_downstream(
    tmp_path, needed
):
    path = tmp_path / "warehouse" / "known"
    original = [
        "Optional: prepare a cover template.",
        f'Optional: check the cover layout in "{path}".',
        f'Prepare the shipping receipt in "{path}".',
    ]
    proposals = [
        {"outcome": text, "workspace_reference": None if i == 0 else str(path)}
        for i, text in enumerate(original)
    ]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(original)
    ]
    edges = [link(0, 1, "Cover template")]
    if needed:
        edges.append(link(1, 2, "Checked cover layout"))
    async with planner(tmp_path, proposals, dependencies=edges, source_assignments=claims) as (
        _,
        client,
        _,
        _,
        release,
    ):
        await register(client, path)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, "\n".join(original), "dependent")
        result = await wait_plan(client, goal, "proposed")
        assert result["unassigned_required"] == int(needed), result
        assert result["closure"] == "open" and not result.get("completion")


@pytest.mark.parametrize("only_optional", [False, True], ids=["mandatory-proof", "only-optional"])
async def test_a_closed_goal_defers_unstarted_extras_and_still_requires_a_live_delivery(
    tmp_path, only_optional
):
    spaces = [tmp_path / name / "project" for name in ("Note", "Cover")]
    original = [
        ("Optional: " if only_optional else "") + f'Inspect the note in "{spaces[0]}".',
        f'Optional: design a cover in "{spaces[1]}".',
    ]
    plan = [dict(outcome=path.parent.name, workspace_reference=str(path)) for path in spaces]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(original)
    ]
    started, release = asyncio.Event(), asyncio.Event()
    requests = 0

    async def reply(_):
        nonlocal requests
        requests += 1
        if requests == 1:
            started.set()
            await release.wait()
            return tool_stream([("read_file", {"path": "note.txt"})])
        if requests == 2:
            proof = submission(paths=["note.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=original[0], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        plan,
        source_assignments=claims,
        main_reply=reply,
        verification_requested=True,
    ) as (app, client, *_):
        active_space, held_space = [await register(client, space) for space in spaces]
        (spaces[0] / "note.txt").write_text("Published", encoding="utf-8")
        initial = await client.get(policy_url(held_space["id"]))
        held = await change(client, held_space["id"], initial, "paused", "hold-extra")
        assert held.status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(original), "defer")
        path = f"{ROOT}/objectives/{goal}"
        try:
            await asyncio.wait_for(started.wait(), 8)
            assert (await client.get(path)).json()["closure"] == "open"
            running = (
                await client.get(
                    ROOT + "/tasks", params={"objective_id": goal, "state": "dispatched"}
                )
            ).json()
            active = (await client.get(f"{ROOT}/tasks/{running['items'][0]['id']}")).json()
        finally:
            release.set()
        await wait_status(client, active["run_id"], "succeeded")
        notice = (await client.get(path)).json()["completion"]
        assert (notice["outcome_count"], notice["unverified_optional_count"]) == (1, 1)
        query = {"objective_id": goal, "state": "optional_deferred"}
        rows = (await client.get(ROOT + "/tasks", params=query)).json()["items"]
        assert len(rows) == 1
        task = (await client.get(f"{ROOT}/tasks/{rows[0]['id']}")).json()
        assert task["workspace_id"] == held_space["id"] and task["activity"] == "optional_deferred"
        assert not task.get("session_id") and not task.get("run_id")
        stopped = await control_task(
            client, f"{ROOT}/tasks/{task['id']}", "stop", epoch, "decline-cover"
        )
        assert stopped.status_code == 202, stopped.text
        after_stop = (await client.get(path)).json()
        assert after_stop["closure"] == "completed" and after_stop["completion"] == notice
        resumed = await change(client, held_space["id"], held, "inherit", "resume-extra")
        assert resumed.status_code == 200
        assert await app.state.dispatcher.managed.journal.reserve(5) is None
        assert not (await client.get(ROOT + "/tasks", params={**query, "state": "ready"})).json()[
            "items"
        ]
        work = "/api/v1/workspaces/" + active_space["id"]
        version = (await client.get(work)).headers["etag"]
        assert (
            await client.patch(work, json={"archived": True}, headers={"If-Match": version})
        ).status_code == 200
        detail = (await client.get(path)).json()
        assert detail["closure"] == "open" and not detail.get("completion")
