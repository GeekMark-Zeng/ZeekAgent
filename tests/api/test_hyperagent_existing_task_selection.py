"""Continuing earlier work selects its native task before anything new can run."""

import sqlite3
from contextlib import closing

import pytest

from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements
from tests.api.test_session_starts import wait_job


async def test_explicit_continuation_waits_for_the_original_task_with_dispatch_enabled(tmp_path):
    state = tmp_path / "service"
    path, elsewhere = tmp_path / "east" / "amber", tmp_path / "west" / "elsewhere"
    state.mkdir()
    plan = [{"outcome": "Recheck the amber ledger", "workspace_reference": str(path)}]
    async with dispatch_service(state, plan) as (_, client, *_):
        workspace = await register(client, path, "Amber")
        other = await register(client, elsewhere, "Elsewhere")
        first = await ordinary(client, workspace, "Inspect arrival notes")
        wanted = await ordinary(client, workspace, "Reconcile the amber ledger", strategy="goal")
        foreign = await ordinary(client, other, "Read a different ledger")
        epoch = await allow_dispatch(client)
        text = f'Continue the previous task in "{path}" and recheck the amber ledger.'
        goal = await accepted(client, epoch, text, "continue")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 0, detail
        (target,) = (await placements(client, goal))["items"]
        assert target.get("existing_task_required") and not target["work_item_id"]
        assert target["workspace"]["id"] == workspace["id"] and target["candidates"] == []
        assert not await task_rows(client, goal)
        eligible = await client.get(
            ROOT + "/adoption-candidates", params={"resolution_id": target["id"]}
        )
        choices = {c["run_id"]: c for c in eligible.json()["items"]}
        assert choices.keys() == {wanted["id"], first["id"]} and foreign["id"] not in choices
        foreign_list = await client.get(
            ROOT + "/adoption-candidates", params={"workspace_id": other["id"]}
        )
        rejected = await client.post(
            f"{ROOT}/objectives/{goal}/adoptions",
            json={
                "database_epoch": epoch,
                "resolution_id": target["id"],
                "run_id": foreign["id"],
                "source_version": foreign_list.json()["items"][0]["source_version"],
            },
            headers=edit("wrong-workspace", target),
        )
        assert rejected.status_code == 409
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 3
        stale_workspace_answer = await client.post(
            f"{ROOT}/objectives/{goal}/target-resolutions",
            json={"database_epoch": epoch, "resolution_id": target["id"], "reference": other["id"]},
            headers=edit("wrong-stage", target),
        )
        assert stale_workspace_answer.status_code == 409
        selected = {
            "database_epoch": epoch,
            "resolution_id": target["id"],
            "run_id": wanted["id"],
            "source_version": choices[wanted["id"]]["source_version"],
        }
        endpoint = f"{ROOT}/objectives/{goal}/adoptions"
        choice = await client.post(endpoint, json=selected, headers=edit("choose-original", target))
        assert choice.status_code == 200, choice.text
        assert choice.json()["adoption_run_id"] == wanted["id"] and not choice.json().get(
            "existing_task_required"
        )
        again = await client.post(endpoint, json=selected, headers=edit("choose-original", target))
        assert again.json() == choice.json()
        (work,) = await dispatched(client, goal, 1)
        assert (work["session_id"], work["development_id"]) == (
            wanted["session_id"],
            wanted["development_id"],
        )
        assert work["execution"]["verification_strategy"] == "goal"
        finished = await wait_status(client, work["run_id"], "succeeded")
        assert finished["execution_limit"]["permission_level"] == "workspace_readonly"
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 3


async def test_missing_original_task_survives_restart_without_opening_a_new_session(tmp_path):
    state, workspace = tmp_path / "service", tmp_path / "harbor"
    state.mkdir()
    plan = [{"outcome": "Inspect the previous report", "workspace_reference": str(workspace)}]
    async with dispatch_service(state, plan) as (_, client, *_):
        selected = await register(client, workspace, "Harbor")
        epoch = await allow_dispatch(client)
        text = (
            f"\u8bf7\u5728\u201c{workspace}\u201d\u4e2d\u7ee7\u7eed\u4e0a\u6b21"
            "\u7684\u4efb\u52a1\uff0c\u6838\u5bf9\u62a5\u544a\u3002"
        )
        goal = await accepted(client, epoch, text, "continue")
        await wait_plan(client, goal, "proposed")
        (original,) = (await placements(client, goal))["items"]
        assert (
            original.get("existing_task_required") and original["workspace"]["id"] == selected["id"]
        )
    async with dispatch_service(state, plan) as (_, client, *_):
        assert await accepted(client, epoch, text, "continue") == goal
        assert (await placements(client, goal))["items"] == [original]
        candidates = await client.get(
            ROOT + "/adoption-candidates", params={"resolution_id": original["id"]}
        )
        assert candidates.status_code == 200 and candidates.json()["items"] == []
        assert await task_rows(client, goal) == []
        assert (await client.get("/api/v1/sessions")).json()["items"] == []
        status = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert status["closure"] == "open" and status["unassigned_required"] >= 1


async def test_selecting_an_ambiguous_workspace_only_advances_to_native_task_selection(tmp_path):
    state = tmp_path / "service"
    state.mkdir()
    plan = [{"outcome": "Review the original shipment", "workspace_reference": "Ledger"}]
    async with dispatch_service(state, plan) as (_, client, *_):
        first = await register(client, tmp_path / "east" / "project", "Ledger")
        second = await register(client, tmp_path / "west" / "project", "Ledger")
        native = await ordinary(client, first, "Compare the shipment")
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client, epoch, "Resume the previous task in Ledger and check the shipment.", "which"
        )
        await wait_plan(client, goal, "proposed")
        (unresolved,) = (await placements(client, goal))["items"]
        assert {w["id"] for w in unresolved["candidates"]} == {first["id"], second["id"]}
        answer = await client.post(
            f"{ROOT}/objectives/{goal}/target-resolutions/{unresolved['id']}/answer",
            json={"database_epoch": epoch, "text": first["id"]},
            headers=edit("choose-workspace", unresolved),
        )
        assert answer.status_code == 200, answer.text
        picked = answer.json()
        assert picked["workspace"]["id"] == first["id"] and picked.get("existing_task_required")
        assert picked["version"] > unresolved["version"] and picked["work_item_id"] is None
        notices = (await client.get(ROOT + "/notifications")).json()["items"]
        notice = next(n for n in notices if n["subject_id"] == picked["id"])
        assert notice["state"] == "pending" and notice["source"]["workspace_id"] == first["id"]
        original = await client.get(
            ROOT + "/adoption-candidates", params={"resolution_id": picked["id"]}
        )
        assert [row["run_id"] for row in original.json()["items"]] == [native["id"]]
        assert await task_rows(client, goal) == []


async def test_continuation_in_one_workspace_leaves_an_independent_workspace_free_to_run(tmp_path):
    state = tmp_path / "service"
    state.mkdir()
    first, other = tmp_path / "one" / "project", tmp_path / "two" / "project"
    old = f'For "{first}": Continue the previous task and compare the cargo.'
    new = f'For "{other}": Write a fresh, independent harbor summary.'
    plan = [
        {"outcome": "Compare cargo", "workspace_reference": str(first)},
        {"outcome": "Prepare a harbor summary", "workspace_reference": str(other)},
    ]
    async with dispatch_service(state, plan) as (app, client, *_):
        one = await register(client, first, "Old")
        two = await register(client, other, "New")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, old + "\n" + new, "mixed")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 1
        pending, independent = (await placements(client, goal))["items"]
        assert pending.get("existing_task_required") and pending["workspace"]["id"] == one["id"]
        assert independent["state"] == "registered" and independent["workspace"]["id"] == two["id"]
        (item,) = await dispatched(client, goal, 1)
        await wait_status(
            client, item["run_id"], "succeeded", database=app.state.connections.business
        )
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_revision_of_the_same_unassigned_outcome_keeps_its_original_task_requirement(
    tmp_path,
):
    path = tmp_path / "amber"
    plan = [{"outcome": "Check the amber report", "workspace_reference": str(path)}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, path, "Amber")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Continue the previous task in "{path}".', "first")
        await wait_plan(client, goal, "proposed")
        (before,) = (await placements(client, goal))["items"]
        followup = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("additional"),
            json={"database_epoch": epoch, "text": f'Include the missing totals in "{path}".'},
        )
        assert followup.status_code == 202, followup.text
        detail = await wait_plan(client, goal, "proposed")
        (next_choice,) = (await placements(client, goal))["items"]
        assert detail["input_revision"] == 2 and detail["work_item_count"] == 0
        assert (
            next_choice.get("existing_task_required")
            and next_choice["workspace"]["id"] == workspace["id"]
        )
        assert next_choice["source_input_id"] != before["source_input_id"]


async def test_only_user_directives_can_request_an_existing_task(tmp_path):
    path = tmp_path / "examples"
    plan = [{"outcome": "Continue the previous task", "workspace_reference": str(path)}]
    text = (
        "> Resume the previous task.\n"
        "Example: Continue the previous task.\n"
        'Write the example "continue the previous task". Do not continue the previous task.\n'
        f'For "{path}": Start a new glossary.'
    )
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        await register(client, path, "Examples")
        goal = await accepted(client, await allow_dispatch(client), text, "new")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(
            client, work["run_id"], "succeeded", database=app.state.connections.business
        )
        (row,) = (await placements(client, goal))["items"]
        assert row["state"] == "registered" and not row.get("existing_task_required")


async def test_registering_a_directory_for_continuation_only_confirms_its_workspace(tmp_path):
    state, path = tmp_path / "service", tmp_path / "harbor"
    state.mkdir()
    path.mkdir()
    plan = [{"outcome": "Check the manifest", "workspace_reference": str(path)}]
    async with dispatch_service(state, plan) as (_, client, *_):
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client,
            epoch,
            f'Register the workspace at "{path}", then resume the original task.',
            "register",
        )
        await wait_plan(client, goal, "proposed")
        (source,) = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
        (job,) = source["workspace_registrations"]
        await wait_job(client, job["job_id"])
        (target,) = (await placements(client, goal))["items"]
        assert target.get("existing_task_required") and target["workspace"]["root_path"] == str(
            path
        )
        assert await task_rows(client, goal) == []


@pytest.mark.parametrize("refine", [False, True], ids=["original", "later-revision"])
async def test_workspace_answer_to_a_preexisting_plan_recovers_the_users_original_instruction(
    tmp_path, refine
):
    state, path = tmp_path / "service", tmp_path / "harbor"
    state.mkdir()
    plan = [{"outcome": "Check the manifest", "workspace_reference": "Harbor"}]
    async with dispatch_service(state, plan) as (_, client, *_):
        workspace = await register(client, path, "Harbor")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Resume the previous task in Harbor.", "legacy")
        await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        assert target["state"] == "needs_choice" and target["workspace"] is None
    # Older releases persisted the original plan and its input, without the continuation receipt.
    with closing(sqlite3.connect(state / "zeek.db")) as stored, stored:
        stored.execute(
            "DELETE FROM zeek_hyper_transitions WHERE objective_id=? "
            "AND action='require_original_task'",
            (goal,),
        )
    async with dispatch_service(state, plan) as (_, client, *_):
        if refine:
            refined = await client.post(
                f"{ROOT}/objectives/{goal}/inputs",
                headers=key("refine-old"),
                json={"database_epoch": epoch, "text": "Also check the Harbor dates."},
            )
            assert refined.status_code == 202, refined.text
            await wait_plan(client, goal, "proposed")
            (target,) = (await placements(client, goal))["items"]
        answer = await client.post(
            f"{ROOT}/objectives/{goal}/target-resolutions/{target['id']}/answer",
            json={"database_epoch": epoch, "text": workspace["id"]},
            headers=edit("confirm", target),
        )
        assert answer.status_code == 200, answer.text
        assert answer.json().get("existing_task_required") and answer.json()["work_item_id"] is None
        assert await task_rows(client, goal) == []
