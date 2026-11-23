"""An explicit native identity designates the user's original ordinary task."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_directed_inputs import send
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_live_adoptions import start_private
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements


async def test_multiple_explicit_ids_for_the_same_task_keep_the_more_specific_reference(tmp_path):
    plan = [{"outcome": "Check the shipment", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        space = await register(client, tmp_path / "harbor")
        prior = await ordinary(client, space, "Original shipment")
        epoch = await allow_dispatch(client)
        text = f"For {prior['id']}: check COUNT_19.\nFor {prior['session_id']}: check HULL_14."
        goal = await accepted(client, epoch, text, "same-native")
        assert (await wait_plan(client, goal, ("proposed", "blocked")))["planning"][
            "status"
        ] == "proposed"
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        (row,) = (await placements(client, goal))["items"]
        assert (
            row["original_execution_ref"] == prior["id"]
            and item["development_id"] == prior["development_id"]
        )
        messages = (await client.get(f"/api/v1/sessions/{prior['session_id']}/messages")).text
        assert all(line in messages for line in text.splitlines())


@pytest.mark.parametrize("reference", ["run", "session", "development", "turn"])
async def test_exact_private_identity_continues_the_original_task_without_opening_a_session(
    tmp_path, reference
):
    root = tmp_path / "amber"
    plan = [{"outcome": "Check the arrival count", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, _, _, requests):
        workspace = await register(client, root)
        wanted = await ordinary(client, workspace, "PRIVATE_AMBER_NOTE", strategy="goal")
        epoch = await allow_dispatch(client)
        target = wanted["id" if reference == "run" else reference + "_id"]
        message = f"Continue {reference} {target}: confirm arrival 24."
        goal = await accepted(client, epoch, message, "continue-original")
        (work,) = await dispatched(client, goal, 1)
        assert (work["session_id"], work["development_id"]) == (
            wanted["session_id"],
            wanted["development_id"],
        )
        assert (
            work["run_id"] != wanted["id"] and work["execution"]["verification_strategy"] == "goal"
        )
        finished = await wait_status(client, work["run_id"], "succeeded")
        assert finished["execution_limit"]["permission_level"] == "workspace_readonly"
        (resolution,) = (await placements(client, goal))["items"]
        assert (
            resolution["adoption_run_id"] == wanted["id"] and resolution["basis"] == "native_task"
        )
        assert resolution["original_execution_ref"] == target
        assert await accepted(client, epoch, message, "continue-original") == goal
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1
        planning = [request for request in requests if "Propose the outcomes" in request]
        assert len(planning) == 1 and "PRIVATE_AMBER_NOTE" not in planning[0]
        assert any(
            "confirm arrival 24" in request for request in requests if request not in planning
        )


async def test_ambiguous_private_session_offers_only_its_own_tasks(tmp_path):
    plan = [{"outcome": "Verify the original manifest", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, tmp_path / "harbor")
        first = await ordinary(client, workspace, "Check the first manifest")
        session = first["session_id"]
        another = await client.post(
            f"/api/v1/sessions/{session}/turns",
            headers=key("second-development"),
            json={
                "development_action": "new",
                "input": {
                    "content_blocks": [{"type": "text", "text": "Check the second manifest"}]
                },
            },
        )
        assert another.status_code == 202, another.text
        second = await wait_status(client, another.json()["run_id"], "succeeded")
        foreign = await ordinary(client, workspace, "Check the neighboring manifest")
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client, epoch, f"Continue session {session}: check the manifest.", "choose"
        )
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        (target,) = (await placements(client, goal))["items"]
        assert target["existing_task_required"] and target["workspace"]["id"] == workspace["id"]
        assert target["original_execution_ref"] == session
        picks = ROOT + "/adoption-candidates"
        eligible = (await client.get(picks, params={"resolution_id": target["id"]})).json()["items"]
        assert {row["run_id"] for row in eligible} == {first["id"], second["id"]}
        current = (await client.get(picks, params={"workspace_id": workspace["id"]})).json()[
            "items"
        ]

        async def choose(run, token):
            source = next(row for row in current if row["run_id"] == run)
            return await client.post(
                f"{ROOT}/objectives/{goal}/adoptions",
                headers=edit(token, target),
                json={
                    "database_epoch": epoch,
                    "resolution_id": target["id"],
                    "run_id": run,
                    "source_version": source["source_version"],
                },
            )

        assert (await choose(foreign["id"], "neighbor")).status_code == 409
        selected = await choose(first["id"], "original")
        assert selected.status_code == 200, selected.text
        (work,) = await dispatched(client, goal, 1)
        assert work["development_id"] == first["development_id"] and work["session_id"] == session
        await wait_status(client, work["run_id"], "succeeded")
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 2


async def test_new_turn_during_planning_cannot_replace_the_pinned_private_run(
    tmp_path, monkeypatch
):
    plan = [{"outcome": "Inspect counts", "workspace_reference": None}]
    seen, release = asyncio.Event(), asyncio.Event()
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        workspace = await register(client, tmp_path / "west")
        original = await ordinary(client, workspace, "Check the quay")
        epoch = await allow_dispatch(client)
        prepare = app.state.hyperagent.targets.prepare_hints

        async def held(*args, **kwargs):
            seen.set()
            await release.wait()
            return await prepare(*args, **kwargs)

        with monkeypatch.context() as paused:
            paused.setattr(app.state.hyperagent.targets, "prepare_hints", held)
            try:
                identifier = original["id"]
                goal = await accepted(
                    client, epoch, f"For {identifier}: inspect additional counts.", "pinned"
                )
                await asyncio.wait_for(seen.wait(), 8)
                newer = await client.post(
                    f"/api/v1/sessions/{original['session_id']}/turns",
                    headers=key("other-turn"),
                    json={
                        "development_action": "continue",
                        "development_id": original["development_id"],
                        "input": {"content_blocks": [{"type": "text", "text": "Private update."}]},
                    },
                )
                assert newer.status_code == 202, newer.text
                await wait_status(client, newer.json()["run_id"], "succeeded")
            finally:
                release.set()
            await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        assert target["existing_task_required"] and not await task_rows(client, goal)
        eligible = await client.get(
            ROOT + "/adoption-candidates", params={"resolution_id": target["id"]}
        )
        assert eligible.json()["items"] == []
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_explicit_native_recipients_receive_only_their_own_original_passage(tmp_path):
    plan = []
    claims = []
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (_, client, *_):
        amber = await register(client, tmp_path / "a" / "work", "Amber")
        blue = await register(client, tmp_path / "b" / "work", "Blue")
        first = await ordinary(client, amber, "Reconcile totals in Amber")
        second = await ordinary(client, blue, "Reconcile totals in Blue")
        epoch = await allow_dispatch(client)
        left = f"For {first['id']}: confirm AMBER_41."
        right = f"For {second['development_id']}: confirm BLUE_29."
        # The coordinator lists the proposals in reverse and supplies no workspace suggestions.
        plan.extend(
            {"outcome": outcome, "workspace_reference": None} for outcome in ("Blue", "Amber")
        )
        for i, text in enumerate((right, left)):
            claims.append(
                {
                    "input_revision": 1,
                    "quote": text,
                    "owner_index": i,
                    "participant_indices": [0, 1],
                }
            )
        goal = await accepted(client, epoch, left + "\n" + right, "two-private")
        works = await dispatched(client, goal, 2)
        for source, own, other in ((first, left, right), (second, right, left)):
            task = next(w for w in works if w["session_id"] == source["session_id"])
            assert task["development_id"] == source["development_id"]
            run = await wait_status(client, task["run_id"], "succeeded")
            assert run["execution_limit"]["work_item_id"] == task["id"]
            inputs = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()[
                "items"
            ]
            messages = json.dumps(inputs)
            assert own in messages and other not in messages
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 2


async def test_resume_by_native_id_within_an_existing_objective(tmp_path):
    plan = [{"outcome": "Check the original ledger", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        actual = await register(client, tmp_path / "a" / "ledger", "Ledger")
        private = await ordinary(client, actual, "Private ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Identify an owner for the checklist.", "unassigned")
        await wait_plan(client, goal, "proposed")
        message = f"Resume task {private['development_id']}: verify the totals."
        receipt = await send(client, goal, epoch, message, "specific")
        assert receipt["objective_id"] == goal
        (work,) = await dispatched(client, goal, 1)
        assert (
            work["session_id"] == private["session_id"]
            and work["development_id"] == private["development_id"]
        )
        await wait_status(client, work["run_id"], "succeeded")


async def test_unaddressed_line_cannot_be_forwarded_to_a_pinned_task_by_the_planner(tmp_path):
    claims = []
    plan = [{"outcome": "Check arrival count", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (_, client, *_):
        space = await register(client, tmp_path / "amber")
        native = await ordinary(client, space, "Review the original register")
        epoch = await allow_dispatch(client)
        command = f"For {native['id']}: confirm AMBER_22."
        separate = "Find someone else for the unrelated PRIVATE_PAPERWORK."
        prompt = command + "\n" + separate
        claims.append(
            {"input_revision": 1, "quote": prompt, "owner_index": 0, "participant_indices": [0]}
        )
        goal = await accepted(client, epoch, prompt, "separate")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        saved = await client.get(f"/api/v1/sessions/{native['session_id']}/messages")
        assert command in saved.text and "PRIVATE_PAPERWORK" not in saved.text
        outcome = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert outcome["closure"] == "open" and outcome["unassigned_required"] >= 1


async def test_original_settled_run_reference_follows_the_current_verified_adoption(tmp_path):
    plan = [{"outcome": "Inspect the original receipt", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, _, _, calls):
        space = await register(client, tmp_path / "harbor")
        original = await ordinary(client, space, "Initial receipt")
        epoch = await allow_dispatch(client)
        ref = original["id"]
        goal = await accepted(client, epoch, f"Continue run {ref}: check freight.", "original-ref")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        text = f"Continue run {ref}: also confirm freight 18."
        assert await accepted(client, epoch, text, "follow-original-ref") == goal
        current = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"][0]
        assert current["deliveries"][0]["work_item_id"] == work["id"]
        assert sum("Propose the outcomes" in entry for entry in calls) == 1


async def test_running_native_reference_takes_over_at_the_native_boundary(tmp_path):
    plan = [{"outcome": "Finish the current inspection", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        _,
        client,
        release,
        invoked,
        _,
    ):
        workspace = await register(client, tmp_path / "quay")
        epoch = await allow_dispatch(client)
        original = await start_private(client, workspace, "Inspect the original receipt")
        await asyncio.wait_for(invoked.wait(), 8)
        previous = (await client.get(f"/api/v1/runs/{original}")).json()
        prompt = f"Continue run {original}: check the date too."
        try:
            goal = await accepted(client, epoch, prompt, "current-run")
            await wait_plan(client, goal, "proposed")
            (placement,) = (await placements(client, goal))["items"]
            assert placement["basis"] == "native_run" and placement["adoption_run_id"] == original
        finally:
            release.set()
        (task,) = await dispatched(client, goal, 1)
        run = await wait_status(client, task["run_id"], "succeeded")
        assert run["id"] == original and run["turn_id"] == previous["turn_id"]
        assert run["generation"] == previous["generation"] + 1
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"


async def test_an_unassignable_extra_proposal_cannot_dispatch_from_an_exact_native_address(
    tmp_path,
):
    root = tmp_path / "harbor"
    plan = [
        {"outcome": title, "workspace_reference": str(root)}
        for title in ("Inspect", "Start a new copy")
    ]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, root)
        first = await ordinary(client, workspace, "Review the harbor")
        epoch = await allow_dispatch(client)
        text = f"Continue run {first['id']}: inspect the report."
        goal = await accepted(client, epoch, text, "extra-proposal")
        decision = await wait_plan(client, goal, "blocked")
        assert decision["planning"]["reason"] == "native_recipient_unclear"
        assert (
            await task_rows(client, goal) == [] and (await placements(client, goal))["items"] == []
        )
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_refining_a_pending_native_choice_keeps_its_session_after_restart(tmp_path):
    path = tmp_path / "amber"
    proposal = {"outcome": "Review the shipment", "workspace_reference": None}
    plan = [proposal]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        space = await register(client, path)
        first = await ordinary(client, space, "Review the shipment slips")
        session = first["session_id"]
        added = await client.post(
            f"/api/v1/sessions/{session}/turns",
            headers=key("separate"),
            json={
                "development_action": "new",
                "input": {
                    "content_blocks": [{"type": "text", "text": "Review the shipment times"}]
                },
            },
        )
        await wait_status(client, added.json()["run_id"], "succeeded")
        await ordinary(client, space, "Unrelated vessel")
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client, epoch, f"Continue session {session}: review the shipment.", "initial"
        )
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
    proposal["workspace_reference"] = str(path)
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        await send(client, goal, epoch, f'Also check the manifest dates in "{path}".', "more")
        detail = await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        assert detail["input_revision"] == 2 and detail["work_item_count"] == 0
        assert target["original_execution_ref"] == session and target["existing_task_required"]
        candidates = (
            await client.get(ROOT + "/adoption-candidates", params={"resolution_id": target["id"]})
        ).json()
        assert len(candidates["items"]) == 2 and {r["session_id"] for r in candidates["items"]} == {
            session
        }


async def test_session_that_gains_a_second_development_while_planning_requires_a_choice(
    tmp_path, monkeypatch
):
    plan = [{"outcome": "Check the slip", "workspace_reference": None}]
    seen, release = asyncio.Event(), asyncio.Event()
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        space = await register(client, tmp_path / "dock")
        first = await ordinary(client, space, "Inspect the slip")
        epoch = await allow_dispatch(client)
        session = first["session_id"]
        prepare = app.state.hyperagent.targets.prepare_hints

        async def held(*args, **kwargs):
            seen.set()
            await release.wait()
            return await prepare(*args, **kwargs)

        monkeypatch.setattr(app.state.hyperagent.targets, "prepare_hints", held)
        try:
            goal = await accepted(
                client, epoch, f"Continue session {session}: check the slip.", "gained"
            )
            await asyncio.wait_for(seen.wait(), 8)
            added = await client.post(
                f"/api/v1/sessions/{session}/turns",
                headers=key("second"),
                json={
                    "development_action": "new",
                    "input": {"content_blocks": [{"type": "text", "text": "Check another slip"}]},
                },
            )
            await wait_status(client, added.json()["run_id"], "succeeded")
        finally:
            release.set()
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        (target,) = (await placements(client, goal))["items"]
        assert target["original_execution_ref"] == session and target["existing_task_required"]


async def test_a_more_precise_native_reference_keeps_the_original_session_instruction(tmp_path):
    plan = [{"outcome": "Review the shipping receipt", "workspace_reference": None}]
    claims = []
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (_, client, *_):
        workspace = await register(client, tmp_path / "warehouse")
        chosen = await ordinary(client, workspace, "First shipping receipt")
        session = chosen["session_id"]
        other = await client.post(
            f"/api/v1/sessions/{session}/turns",
            headers=key("related"),
            json={
                "development_action": "new",
                "input": {"content_blocks": [{"type": "text", "text": "Another shipping receipt"}]},
            },
        )
        await wait_status(client, other.json()["run_id"], "succeeded")
        epoch = await allow_dispatch(client)
        initial = f"For {session}: check DOCK_28."
        goal = await accepted(client, epoch, initial, "session-choice")
        assert (await wait_plan(client, goal, "proposed"))["work_item_count"] == 0
        precise = f"Continue run {chosen['id']}: verify TONNAGE_12."
        for revision, words in enumerate((initial, precise), 1):
            claims.append(
                {
                    "input_revision": revision,
                    "quote": words,
                    "owner_index": 0,
                    "participant_indices": [0],
                }
            )
        await send(client, goal, epoch, precise, "exact-choice")
        (work,) = await dispatched(client, goal, 1)
        assert work["development_id"] == chosen["development_id"]
        await wait_status(client, work["run_id"], "succeeded")
        messages = (await client.get(f"/api/v1/sessions/{session}/messages")).text
        assert initial in messages and precise in messages
