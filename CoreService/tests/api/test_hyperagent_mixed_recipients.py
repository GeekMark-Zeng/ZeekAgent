"""A single, explicitly addressed input can continue managed and ordinary tasks together."""

import asyncio
from collections import Counter

import pytest

from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_directed_inputs import source_record
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    control,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_live_adoptions import start_private
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_restore_review import restore
from tests.api.test_hyperagent_restore_tasks import scoped
from tests.api.test_hyperagent_targets import edit, placements
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


async def next_turn(client, task, previous):
    async with asyncio.timeout(12):
        while True:
            row = (await client.get(f"{ROOT}/tasks/{task}")).json()
            if row["run_id"] and row["run_id"] != previous:
                return row
            await asyncio.sleep(0.03)


async def submit(client, endpoint, epoch, text, token):
    return await client.post(
        endpoint, headers=key(token), json={"database_epoch": epoch, "text": text}
    )


@pytest.mark.parametrize("global_entry", [True, False], ids=["global", "objective"])
async def test_one_input_continues_both_original_tasks_under_the_existing_objective(
    tmp_path, global_entry
):
    left, right = tmp_path / "west" / "project", tmp_path / "east" / "project"
    initial = f'For "{left}": inspect the current ledger.'
    plan = [{"outcome": "Inspect the current ledger", "workspace_reference": str(left)}]
    async with dispatch_service(tmp_path, plan) as (_, client, _, _, requests):
        await register(client, left, "Managed")
        east = await register(client, right, "Ordinary")
        native = await ordinary(client, east, "Inspect private manifests", strategy="goal")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, initial, "initial")
        (before,) = await dispatched(client, goal, 1)
        await wait_status(client, before["run_id"], "succeeded")
        old_line = f"For {before['id']}: confirm WEST_41."
        new_line = f"Continue run {native['id']}: confirm EAST_29."
        prompt = old_line + "\n" + new_line
        endpoint = ROOT + ("/objectives" if global_entry else f"/objectives/{goal}/inputs")
        first = await submit(client, endpoint, epoch, prompt, "mixed")
        assert first.status_code == 202, first.text
        receipt = first.json()
        assert receipt["objective_id"] == goal and receipt["input_revision"] == 2
        assert (await submit(client, endpoint, epoch, prompt, "mixed")).json() == receipt
        source = await source_record(client, goal, receipt)
        assert source["text"] == prompt and source["additional_targets_plan_revision"] == 1
        assert [d["work_item_id"] for d in source["deliveries"]] == [before["id"]]
        after = await next_turn(client, before["id"], before["run_id"])
        works = await dispatched(client, goal, 2)
        extra = next(w for w in works if w["id"] != before["id"])
        assert (after["session_id"], after["development_id"]) == (
            before["session_id"],
            before["development_id"],
        )
        assert (extra["session_id"], extra["development_id"]) == (
            native["session_id"],
            native["development_id"],
        )
        assert extra["execution"]["verification_strategy"] == "goal"
        for w, line, absent in ((after, old_line, "EAST_29"), (extra, new_line, "WEST_41")):
            run = await wait_status(client, w["run_id"], "succeeded")
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            messages = (await client.get(f"/api/v1/sessions/{w['session_id']}/messages")).text
            assert line in messages and absent not in messages
        (added,) = (await placements(client, goal, input_revision=2))["items"]
        assert (
            added["work_item_id"] == extra["id"] and added["source_input_id"] == receipt["input_id"]
        )
        assert (
            added["source_input_revision"] == 2 and added["original_execution_ref"] == native["id"]
        )
        (original,) = (await placements(client, goal, input_revision=1))["items"]
        assert original["work_item_id"] == before["id"]
        requirements = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert {item["text"] for item in requirements} == {initial, old_line, new_line}
        assert len((await client.get(ROOT + "/objectives")).json()["items"]) == 1
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 2
        assert sum("Propose the outcomes" in r for r in requests) == 1


async def test_one_unresolved_private_session_does_not_hold_the_managed_recipient(tmp_path):
    state, path = tmp_path / "service", tmp_path / "warehouse"
    state.mkdir()
    plan = [{"outcome": "Inspect the warehouse", "workspace_reference": str(path)}]
    async with dispatch_service(state, plan) as (_, client, *_):
        workspace = await register(client, path)
        first = await ordinary(client, workspace, "Inspect warehouse slips")
        session = first["session_id"]
        second = await client.post(
            f"/api/v1/sessions/{session}/turns",
            headers=key("other-development"),
            json={
                "development_action": "new",
                "input": {"content_blocks": [{"type": "text", "text": "Inspect warehouse cranes"}]},
            },
        )
        assert second.status_code == 202
        other = await wait_status(client, second.json()["run_id"], "succeeded")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{path}".', "initial")
        (managed,) = await dispatched(client, goal, 1)
        await wait_status(client, managed["run_id"], "succeeded")
        prompt = (
            f"For {managed['run_id']}: confirm AUDIT_72.\n"
            f"Resume session {session}: review CRATES_38."
        )
        result = await submit(client, ROOT + "/objectives", epoch, prompt, "ambiguous-private")
        assert result.status_code == 202, result.text
        receipt = result.json()
        advanced = await next_turn(client, managed["id"], managed["run_id"])
        await wait_status(client, advanced["run_id"], "succeeded")
        (pending,) = (await placements(client, goal, input_revision=2))["items"]
        assert pending["existing_task_required"] and pending["original_execution_ref"] == session
        assert len(await task_rows(client, goal)) == 1
        selected = (
            await client.get(ROOT + "/adoption-candidates", params={"resolution_id": pending["id"]})
        ).json()["items"]
        assert {c["run_id"] for c in selected} == {first["id"], other["id"]}
    async with dispatch_service(state, plan) as (_, client, *_):
        assert (
            await submit(client, ROOT + "/objectives", epoch, prompt, "ambiguous-private")
        ).json() == receipt
        assert (await placements(client, goal, input_revision=2))["items"] == [pending]
        candidate = next(c for c in selected if c["run_id"] == first["id"])
        chosen = await client.post(
            f"{ROOT}/objectives/{goal}/adoptions",
            headers=edit("pick-private", pending),
            json={
                "database_epoch": epoch,
                "resolution_id": pending["id"],
                "run_id": first["id"],
                "source_version": candidate["source_version"],
            },
        )
        assert chosen.status_code == 200, chosen.text
        (private,) = [t for t in await dispatched(client, goal, 2) if t["id"] != managed["id"]]
        assert (
            private["session_id"] == session
            and private["development_id"] == first["development_id"]
        )
        await wait_status(client, private["run_id"], "succeeded")
        current = (await client.get(f"{ROOT}/tasks/{managed['id']}")).json()
        assert current["run_id"] == advanced["run_id"]


async def test_final_receipt_requires_both_originals_to_verify_their_own_part(tmp_path):
    west, east = tmp_path / "warehouse" / "ledger", tmp_path / "quay" / "ledger"
    initial = f'For "{west}": inspect BASE_09.'
    ordinary_note = "Inspect the original quay manifest."
    lines = {"initial": [initial]}
    plan = [{"workspace_reference": str(west), "outcome": "Inspect BASE_09."}]
    owners = [dict(input_revision=1, quote=initial, owner_index=0, participant_indices=[0])]
    entered, release, calls = asyncio.Event(), asyncio.Event(), Counter()

    async def verify(body):
        context = str(body["messages"])
        if "CRANE_31" in context:
            name = "east"
        elif "RAIL_74" in context:
            name = "west"
        else:
            name = "initial"
        calls[name] += 1
        if calls[name] == 1:
            if name == "east":
                entered.set()
                await release.wait()
            return tool_stream([("read_file", {"path": "ledger.txt"})])
        if calls[name] == 2:
            proof = submission(paths=["ledger.txt"])
            item = proof["report"]["acceptance_items"][0]
            proof["report"]["acceptance_items"] = [
                dict(item, requirement=line, evidence_kind="inspection") for line in lines[name]
            ]
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    async def original_answer(_):
        return chat_stream()

    async with dispatch_service(tmp_path, plan, main_reply=original_answer) as (_, client, *_):
        await register(client, west, "Warehouse")
        space = await register(client, east, "Quay")
        for directory in (west, east):
            (directory / "ledger.txt").write_text(directory.name, encoding="utf-8")
        ordinary_run = await ordinary(client, space, ordinary_note)
    async with dispatch_service(
        tmp_path,
        plan,
        source_assignments=owners,
        main_reply=verify,
        verification_requested=True,
    ) as (_, client, *_):
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, initial, "initial")
        endpoint = f"{ROOT}/objectives/{goal}"
        (managed,) = await dispatched(client, goal, 1)
        await wait_status(client, managed["run_id"], "succeeded")
        before = (await client.get(endpoint)).json()
        assert before["closure"] == "completed", before
        old_line = f"For {managed['id']}: inspect RAIL_74."
        new_line = f"For {ordinary_run['id']}: inspect CRANE_31."
        lines.update(west=[initial, old_line], east=[new_line])
        try:
            result = await submit(
                client, ROOT + "/objectives", epoch, old_line + "\n" + new_line, "mixed"
            )
            assert result.status_code == 202, result.text
            await asyncio.wait_for(entered.wait(), 12)
            advanced = await next_turn(client, managed["id"], managed["run_id"])
            await wait_status(client, advanced["run_id"], "succeeded")
            partial = (await client.get(endpoint + "/requirements")).json()["items"]
            assert {r["text"]: r["state"] for r in partial} == {
                initial: "local_verified",
                old_line: "local_verified",
                new_line: "awaiting_evidence",
            }
            assert (await client.get(endpoint)).json()["closure"] == "open"
        finally:
            release.set()
        added = next(w for w in await dispatched(client, goal, 2) if w["id"] != managed["id"])
        await wait_status(client, added["run_id"], "succeeded")
        complete = (await client.get(endpoint)).json()
        assert (
            complete["closure"] == "completed" and complete["completion"]["outcome_count"] == 3
        ), complete
        assert complete["completion"]["id"] != before["completion"]["id"]
        checks = (await client.get(endpoint + "/requirements")).json()["items"]
        assert {r["text"]: r["evidence"]["run_id"] for r in checks} == {
            initial: advanced["run_id"],
            old_line: advanced["run_id"],
            new_line: added["run_id"],
        }


async def test_a_mixed_input_hands_over_the_active_run_once_at_its_native_boundary(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def answer(body):
        if "ORIGINAL_LIVE_66" in str(body["messages"]) and not entered.is_set():
            entered.set()
            await release.wait()
        return chat_stream()

    root = tmp_path / "cargo"
    plans = [{"outcome": "Check weights", "workspace_reference": str(root)}]
    async with dispatch_service(tmp_path, plans, main_reply=answer) as (_, client, *_):
        space = await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check weights in "{root}".', "initial")
        (managed,) = await dispatched(client, goal, 1)
        await wait_status(client, managed["run_id"], "succeeded")
        original = await start_private(client, space, "ORIGINAL_LIVE_66")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            prior = (await client.get(f"/api/v1/runs/{original}")).json()
            managed_line = f"For {managed['id']}: check SCALE_11."
            live_line = f"For {prior['development_id']}: check DOCK_52."
            alias_line = f"Continue run {original}: confirm DOCK_53."
            body = "\n".join((managed_line, live_line, alias_line))
            endpoint = ROOT + "/objectives"
            first, retry = await asyncio.gather(
                *(submit(client, endpoint, epoch, body, "handover") for _ in range(2))
            )
            assert first.status_code == retry.status_code == 202, first.text
            assert first.json() == retry.json()
            (added,) = (await placements(client, goal, input_revision=2))["items"]
            assert (added["basis"], added["original_execution_ref"]) == ("native_run", original)
        finally:
            release.set()
        works = await dispatched(client, goal, 2)
        live = next(r for r in works if r["id"] != managed["id"])
        run = await wait_status(client, live["run_id"], "succeeded")
        assert (run["id"], run["turn_id"], run["generation"]) == (
            original,
            prior["turn_id"],
            prior["generation"] + 1,
        )
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        checks = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        ownership = {r["text"]: r["owner_task_id"] for r in checks if r["input_revision"] == 2}
        assert ownership == {
            managed_line: managed["id"],
            live_line: live["id"],
            alias_line: live["id"],
        }


@pytest.mark.parametrize("pause", [True, False], ids=["paused", "conflicting-objectives"])
async def test_mixed_input_obeys_parent_intent_and_objective_ownership(tmp_path, pause):
    path = tmp_path / "port"
    plan = [{"outcome": "Inspect the port", "workspace_reference": str(path)}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        space = await register(client, path)
        private = await ordinary(client, space, "Count harbor cargo")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check "{path}".', "first")
        (managed,) = await dispatched(client, goal, 1)
        await wait_status(client, managed["run_id"], "succeeded")
        prompt = f"For {managed['id']}: inspect BERTH_82.\nFor {private['id']}: inspect HULL_52."
        if pause:
            await control(client, goal, epoch, "pause")
            receipt = await submit(client, ROOT + "/objectives", epoch, prompt, "held")
            assert receipt.status_code == 202, receipt.text
            assert (await source_record(client, goal, receipt.json()))["deliveries"][0][
                "state"
            ] == "held"
            assert (await client.get(f"{ROOT}/tasks/{managed['id']}")).json()["run_id"] == managed[
                "run_id"
            ]
            prior = (await client.get(f"/api/v1/sessions/{private['session_id']}/runs")).json()[
                "items"
            ]
            assert [r["id"] for r in prior] == [private["id"]]
            await control(client, goal, epoch, "resume")
            advanced = await next_turn(client, managed["id"], managed["run_id"])
            for w in await dispatched(client, goal, 2):
                await wait_status(client, w["run_id"], "succeeded")
            assert advanced["session_id"] == managed["session_id"]
        else:
            different = await accepted(client, epoch, f'Check another slip in "{path}".', "other")
            (foreign,) = await dispatched(client, different, 1)
            await wait_status(client, foreign["run_id"], "succeeded")
            for url, text in (
                (f"{ROOT}/objectives/{different}/inputs", prompt),
                (ROOT + "/objectives", prompt + f"\nFor {foreign['id']}: check DATES_77."),
            ):
                failure = await submit(client, url, epoch, text, "conflict-" + str(len(text)))
                assert failure.status_code == 409, failure.text
            for original in (goal, different):
                assert (
                    len((await client.get(f"{ROOT}/objectives/{original}/inputs")).json()["items"])
                    == 1
                )
                assert len(await task_rows(client, original)) == 1


async def test_restored_mixed_input_cannot_replay_either_private_or_managed_instruction(tmp_path):
    space_path = tmp_path / "port"
    plans = [{"outcome": "Inspect the port", "workspace_reference": str(space_path)}]
    async with dispatch_service(tmp_path, plans) as (_, client, *_):
        space = await register(client, space_path)
        native = await ordinary(client, space, "Original private slip")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{space_path}".', "initial")
        (managed,) = await dispatched(client, goal, 1)
        await wait_status(client, managed["run_id"], "succeeded")
        await control(client, goal, epoch, "pause")
        prompt = f"For {managed['id']}: inspect CARGO_42.\nFor {native['id']}: inspect LEDGER_17."
        result = await submit(client, ROOT + "/objectives", epoch, prompt, "mixed")
        assert result.status_code == 202, result.text
        (addition,) = (await placements(client, goal, input_revision=2))["items"]
        assert addition["work_item_id"] and not addition.get("instruction_received")

    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, plans) as (_, client, _, _, requests):
        path = f"{ROOT}/objectives/{goal}"
        current = await client.get(path)
        assert current.json()["review_required"]
        review = (await client.get(path + "/restore-review")).json()
        denial = await client.post(
            path + "/resume",
            headers={**key("unsupported-native-replay"), "If-Match": current.headers["etag"]},
            json=scoped(review, addition["work_item_id"], "Continue the original instruction."),
        )
        assert denial.status_code == 409, denial.text
        assert not (await placements(client, goal, input_revision=2))["items"][0].get(
            "instruction_received"
        )
        for session, expected in (
            (native["session_id"], native["id"]),
            (managed["session_id"], managed["run_id"]),
        ):
            saved = (await client.get(f"/api/v1/sessions/{session}/runs")).json()["items"]
            assert [r["id"] for r in saved] == [expected]
        assert not requests
