"""Assign execution preferences from the original instruction to the named recipient."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_execution_settings import edit
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import document, wait_plan
from tests.api.test_hyperagent_receiver_capabilities import settled_placement
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_restore_review import restore
from tests.api.test_hyperagent_restore_tasks import bound, scoped
from tests.api.test_hyperagent_targets import edit as version_headers
from tests.api.test_hyperagent_targets import placements
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


def configured():
    config = document()
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    for name in ("inspector", "recorder"):
        profiles.append(
            dict(
                profiles[0],
                name=name,
                reasoning=True,
                reasoning_effort="low",
                reasoning_effort_levels=["low", "high"],
            )
        )
    return config


def claims(lines):
    return [
        {"input_revision": 1, "quote": line, "owner_index": i, "participant_indices": [i]}
        for i, line in enumerate(lines)
    ]


@pytest.mark.parametrize("shared", [False, True], ids=["different-workspaces", "same-workspace"])
async def test_original_instructions_assign_model_effort_and_permission_per_work_item(
    tmp_path, shared
):
    plans, sources, recorded = [], [], {}
    labels = ["Inspect warehouse stock", "Record received boxes", "Check the shipment date"]

    async def reply(body):
        context = json.dumps(body["messages"])
        for label in labels:
            if label in context:
                recorded[label] = (body["model"], body.get("reasoning_effort"))
        return chat_stream()

    async with dispatch_service(
        tmp_path, plans, config=configured(), source_assignments=sources, main_reply=reply
    ) as (_, client, *_):
        west = await register(client, tmp_path / "west" / "yard", "West")
        east = west if shared else await register(client, tmp_path / "east" / "depot", "East")
        rows = [west, east, west]
        lines = [
            f"For {west['id']}: use model first/inspector with high reasoning "
            "and read-only access to inspect stock.",
            f"\u7ed9 {east['id']}\uff1a\u4f7f\u7528\u6a21\u578b first/recorder\uff0c"
            "\u63a8\u7406\u5f3a\u5ea6\u4f4e\uff0c\u6388\u4e88\u5de5\u4f5c\u533a"
            "\u8bfb\u5199\u6743\u9650\uff0c"
            "\u767b\u8bb0\u7bb1\u6570\u3002",
            f"For {west['id']}: check the date in the shipment notice.",
        ]
        sources.extend(claims(lines))
        plans.extend(
            {"outcome": label, "workspace_reference": space["id"]}
            for label, space in zip(labels, rows, strict=True)
        )
        epoch = await allow_dispatch(client)
        payload = {"database_epoch": epoch, "text": "\n".join(lines)}
        original = await client.post(ROOT + "/objectives", headers=key("departures"), json=payload)
        assert original.status_code == 202, original.text
        goal = original.json()["objective_id"]
        items = {r["outcome"]: r for r in await dispatched(client, goal, 3)}
        runs = [await wait_status(client, items[label]["run_id"], "succeeded") for label in labels]
        assert [recorded[label] for label in labels] == [
            ("inspector", "high"),
            ("recorder", "low"),
            ("test-model", None),
        ]
        assert [run["execution_limit"]["permission_level"] for run in runs] == [
            "workspace_readonly",
            "workspace_full",
            "workspace_readonly",
        ]
        assert [items[label]["permission_ceiling"] for label in labels] == [
            "workspace_readonly",
            "workspace_full",
            "workspace_readonly",
        ]
        third = items[labels[2]]
        denied = await edit(
            client,
            f"{ROOT}/tasks/{third['id']}",
            epoch,
            third,
            {"permission_level": "workspace_full"},
            "unrelated-grant",
        )
        assert denied.status_code == 403
        assert (await client.get(ROOT)).json()["effective_model_ref"] == "first/test-model"
        assert (
            await client.post(ROOT + "/objectives", headers=key("departures"), json=payload)
        ).json() == original.json()


async def test_examples_and_an_explicit_overall_ceiling_cannot_grant_workspace_writes(tmp_path):
    proposals, assignments = [], []
    async with dispatch_service(
        tmp_path, proposals, config=configured(), source_assignments=assignments
    ) as (_, client, *_):
        west = await register(client, tmp_path / "west" / "yard", "West")
        east = await register(client, tmp_path / "east" / "depot", "East")
        lines = [
            f"For {west['id']}: use model first/inspector with full access "
            "to inspect the manifest.",
            f"For {east['id']}: document the example 'use model first/recorder with full access'.",
        ]
        proposals.extend(
            [
                {"outcome": "Inspect the manifest", "workspace_reference": west["id"]},
                {"outcome": "Describe access levels", "workspace_reference": east["id"]},
            ]
        )
        assignments.extend(claims(lines))
        response = await client.post(
            ROOT + "/objectives",
            headers=key("limited"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": "\n".join(
                    [*lines, f"> For {east['id']}: use model first/recorder with full access."]
                ),
                "execution_settings": {"permission_level": "workspace_readonly"},
            },
        )
        assert response.status_code == 202, response.text
        items = sorted(
            await dispatched(client, response.json()["objective_id"], 2), key=lambda i: i["outcome"]
        )
        assert [item["current_model_ref"] for item in items] == [
            "first/test-model",
            "first/inspector",
        ]
        assert all(item["permission_ceiling"] == "workspace_readonly" for item in items)


@pytest.mark.parametrize(
    "instruction",
    [
        "grant workspace write access only after I approve, then update the inventory.",
        "use model first/recorder or first/inspector to inspect the stock.",
    ],
)
async def test_an_unresolved_condition_or_alternative_never_starts_a_receiver(
    tmp_path, instruction
):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (_, client, *_):
        space = await register(client, tmp_path / "dock")
        plans.append({"outcome": "Inspect the stock", "workspace_reference": space["id"]})
        response = await client.post(
            ROOT + "/objectives",
            headers=key("conditional"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": f"For {space['id']}: {instruction}",
            },
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"]["reason"] == "receiver_settings_unclear"
        assert not (await client.get("/api/v1/sessions")).json()["items"]


async def test_a_shared_approval_condition_is_checked_before_issuing_a_named_write_grant(tmp_path):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (_, client, *_):
        space = await register(client, tmp_path / "dock")
        plans.append({"outcome": "Review the boxes", "workspace_reference": space["id"]})
        res = await client.post(
            ROOT + "/objectives",
            headers=key("shared-condition"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": f"For {space['id']}: grant workspace write access, review the boxes.\n"
                "All changes require my approval before writing.",
            },
        )
        assert res.status_code == 422, res.text
        assert res.json()["error"]["details"]["reason"] == "receiver_settings_unclear"
        assert not (await client.get("/api/v1/sessions")).json()["items"]


async def test_one_uncertain_recipient_holds_only_its_work_item_below_the_overall_write_ceiling(
    tmp_path,
):
    plans, sources = [], []
    async with dispatch_service(
        tmp_path, plans, config=configured(), source_assignments=sources
    ) as (app, client, *_):
        west = await register(client, tmp_path / "west" / "dock", "Dock")
        east = await register(client, tmp_path / "east" / "desk", "Desk")
        lines = [
            f"For {west['id']}: grant workspace write access only after I approve, "
            "then inspect the manifest.",
            f"For {east['id']}: use model first/inspector with high reasoning and read-only access "
            "to inspect the bill.",
        ]
        sources.extend(claims(lines))
        plans.extend(
            [
                {"outcome": "Inspect the manifest", "workspace_reference": west["id"]},
                {"outcome": "Inspect the bill", "workspace_reference": east["id"]},
            ]
        )
        epoch = await allow_dispatch(client)
        res = await client.post(
            ROOT + "/objectives",
            headers=key("split-review"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(lines),
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert res.status_code == 202, res.text
        goal = res.json()["objective_id"]
        pending = await settled_placement(app, client, goal, west["id"])
        assert not pending["run_id"] and pending["dispatch_reason"] == "receiver_settings_unclear"
        assert pending["permission_ceiling"] == "workspace_readonly"
        peer = await settled_placement(app, client, goal, east["id"])
        run = await wait_status(client, peer["run_id"], "succeeded")
        assert (
            peer["current_reasoning_effort"] == "high"
            and run["execution_limit"]["permission_level"] == "workspace_readonly"
        )
        denied = await edit(
            client,
            ROOT + "/tasks/" + pending["id"],
            epoch,
            pending,
            {"permission_level": "workspace_full"},
            "not-yet",
        )
        assert (
            denied.status_code == 403
            and len((await client.get("/api/v1/sessions")).json()["items"]) == 1
        )


async def test_spreadsheet_modeling_as_a_task_does_not_select_a_different_model(tmp_path):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (_, client, *_):
        space = await register(client, tmp_path / "dock")
        plans.append({"outcome": "Forecast cargo demand", "workspace_reference": space["id"]})
        res = await client.post(
            ROOT + "/objectives",
            headers=key("forecast"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": f"For {space['id']}: model the expected cargo demand.",
            },
        )
        (item,) = await dispatched(client, res.json()["objective_id"], 1)
        assert item["current_model_ref"] == "first/test-model"
        assert not item["requested_settings"].get("model_ref")


async def test_planning_only_previews_the_receivers_choices_without_issuing_dispatch_authority(
    tmp_path,
):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (_, client, *_):
        space = await register(client, tmp_path / "tally")
        plans.append({"outcome": "Count the boxes", "workspace_reference": space["id"]})
        state = (await client.get(ROOT)).json()
        assert state["enabled"] and not state["dispatch_enabled"]
        response = await client.post(
            ROOT + "/objectives",
            headers=key("preview"),
            json={
                "database_epoch": state["database_epoch"],
                "text": f"For {space['id']}: use model first/recorder "
                "with high reasoning and workspace write access to count the boxes.",
            },
        )
        goal = response.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        (row,) = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()["items"]
        path = ROOT + "/tasks/" + row["id"]
        detail = (await client.get(path)).json()
        assert detail["requested_settings"]["model_ref"] == "first/recorder"
        assert detail["requested_settings"]["reasoning_effort"] == "high"
        assert (
            detail["requested_settings"]["permission_level"] == "workspace_full"
            and not detail["permission_ceiling"]
        )
        await allow_dispatch(client)
        enabled = (await client.get(path)).json()
        assert (
            enabled["dispatch_reason"] == "source_dispatch_not_authorized" and not enabled["run_id"]
        )
        assert not (await client.get("/api/v1/sessions")).json()["items"]


@pytest.mark.parametrize(
    "template",
    [
        "For {ref}: inspect the manifest, using model first/inspector with high reasoning "
        "and read-only access.",
        "\u8ba9{ref}\u6838\u5bf9\u6e05\u5355\uff0c\u4f7f\u7528 first/inspector \u6a21\u578b\uff0c"
        "\u63a8\u7406\u5f3a\u5ea6\u9ad8\uff0c\u6743\u9650\u4e3a\u5de5\u4f5c"
        "\u533a\u53ea\u8bfb\u3002",
    ],
    ids=["english", "chinese"],
)
async def test_task_description_can_precede_its_explicit_execution_settings(tmp_path, template):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (_, client, *_):
        space = await register(client, tmp_path / "cargo")
        plans.append({"outcome": "Inspect cargo", "workspace_reference": space["id"]})
        res = await client.post(
            ROOT + "/objectives",
            headers=key("suffix"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": template.format(ref=space["id"]),
            },
        )
        (item,) = await dispatched(client, res.json()["objective_id"], 1)
        assert (item["current_model_ref"], item["current_reasoning_effort"]) == (
            "first/inspector",
            "high",
        )
        assert item["permission_ceiling"] == "workspace_readonly"


async def test_addressed_settings_decided_after_restart_apply_only_to_the_confirmed_workspace(
    tmp_path,
):
    plans = [{"outcome": "Inspect the shipping documents", "workspace_reference": "Depot"}]
    line = (
        "For Depot: use model first/inspector with high reasoning and read-only access "
        "to inspect the manifest."
    )
    async with dispatch_service(
        tmp_path, plans, config=configured(), source_assignments=claims([line])
    ) as (_, client, *_):
        await register(client, tmp_path / "east" / "depot", "Depot")
        other = await register(client, tmp_path / "west" / "depot", "Depot")
        epoch = await allow_dispatch(client)
        res = await client.post(
            ROOT + "/objectives", headers=key("depot"), json={"database_epoch": epoch, "text": line}
        )
        goal = res.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        (pending,) = (await placements(client, goal))["items"]
        assert pending["state"] == "needs_choice" and not pending["work_item_id"]
        assert not (await client.get("/api/v1/sessions")).json()["items"]
    async with dispatch_service(tmp_path, [], config=configured()) as (_, client, *_):
        path = f"{ROOT}/objectives/{goal}/target-resolutions/{pending['id']}/answer"
        payload = {"database_epoch": epoch, "text": other["root_path"]}
        headers = version_headers("confirmed-depot", pending)
        picked = await client.post(path, headers=headers, json=payload)
        assert picked.status_code == 200, picked.text
        (item,) = await dispatched(client, goal, 1)
        assert (
            item["workspace_id"] == other["id"] and item["current_model_ref"] == "first/inspector"
        )
        assert item["current_reasoning_effort"] == "high"
        assert (await client.post(path, headers=headers, json=payload)).json() == picked.json()
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


@pytest.mark.parametrize("name,works", [("inspector", True), ("missing-receiver", False)])
async def test_unqualified_receiver_model_requires_one_configured_authorized_match(
    tmp_path, name, works
):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (app, client, *_):
        space = await register(client, tmp_path / "customs")
        plans.append({"outcome": "Check the shipment count", "workspace_reference": space["id"]})
        reply = await client.post(
            ROOT + "/objectives",
            headers=key("by-name"),
            json={
                "database_epoch": await allow_dispatch(client),
                "text": f"For {space['id']}: use model {name} with high reasoning "
                "to check the shipment count.",
            },
        )
        work = await settled_placement(app, client, reply.json()["objective_id"], space["id"])
        if works:
            assert work["state"] == "dispatched" and work["current_model_ref"].endswith("/" + name)
            assert work["current_reasoning_effort"] == "high"
        else:
            assert (
                work["state"] == "dispatch_blocked"
                and work["dispatch_reason"] == "model_reference_required"
            )
            assert not work["run_id"] and not (await client.get("/api/v1/sessions")).json()["items"]


async def test_a_named_write_grant_allows_only_its_working_copy_and_preserves_the_original_session(
    tmp_path,
):
    plans, quotes, issued = [], [], set()
    dirs = [tmp_path / "inbound" / "desk", tmp_path / "outbound" / "yard"]
    names = ["Record shipment WEST_552", "Inspect shipment EAST_189"]
    config = configured()
    for profile in config["providers"]["first"]["definition"]["model_profiles"]:
        profile["tool_calling"] = True

    async def act(body):
        context = str(body["messages"])
        for label in names:
            if label in context and label not in issued:
                issued.add(label)
                return tool_stream([("write_file", {"path": "receipt.txt", "content": label})])
        return chat_stream()

    async with dispatch_service(
        tmp_path, plans, source_assignments=quotes, config=config, main_reply=act
    ) as (app, client, *_):
        first = await register(client, dirs[0], "Inbound")
        second = await register(client, dirs[1], "Outbound")
        old = await ordinary(client, second, "An earlier independent conversation.")
        session = old["session_id"]
        address = "/api/v1/sessions/" + session
        before = (await client.get(address)).json()
        plans.extend(
            [
                {"outcome": names[0], "workspace_reference": first["id"]},
                {"outcome": names[1], "workspace_reference": session},
            ]
        )
        lines = [
            f"For {first['id']}: use model first/recorder, grant workspace write access, "
            "record shipment WEST_552.",
            f"Start a new task in session {session}: use model first/inspector with "
            "high reasoning and "
            "read-only access to inspect shipment EAST_189.",
        ]
        quotes.extend(claims(lines))
        res = await client.post(
            ROOT + "/objectives",
            headers=key("receipt"),
            json={"database_epoch": await allow_dispatch(client), "text": "\n".join(lines)},
        )
        items = {r["outcome"]: r for r in await dispatched(client, res.json()["objective_id"], 2)}
        for label in names:
            await wait_status(
                client, items[label]["run_id"], "succeeded", database=app.state.connections.business
            )
        assert issued == set(names)
        assert (dirs[0] / "receipt.txt").read_text() == names[0] and not (
            dirs[1] / "receipt.txt"
        ).exists()
        assert (
            items[names[1]]["session_id"] == session
            and items[names[1]]["current_model_ref"] == "first/inspector"
        )
        assert items[names[1]]["current_reasoning_effort"] == "high"
        after = (await client.get(address)).json()
        for field in ("model_ref", "reasoning_effort", "permission_level"):
            assert before[field] == after[field]
        assert (await client.get("/api/v1/runs/" + old["id"])).json() == old


async def test_ambiguous_task_ownership_can_be_resolved_individually_without_sharing_a_grant(
    tmp_path,
):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (app, client, *_):
        space = await register(client, tmp_path / "dock")
        for result in ("Inspect orders", "Inspect inventory"):
            plans.append({"outcome": result, "workspace_reference": space["id"]})
        epoch = await allow_dispatch(client)
        res = await client.post(
            ROOT + "/objectives",
            headers=key("ambiguous"),
            json={
                "database_epoch": epoch,
                "text": f"For {space['id']}: use model first/inspector with workspace write access "
                "to inspect the dock.",
            },
        )
        goal = res.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        items = []
        for plan in plans:
            i = await settled_placement(app, client, goal, space["id"], plan["outcome"])
            assert (
                i["state"] == "dispatch_blocked"
                and i["dispatch_reason"] == "receiver_settings_unclear"
            )
            assert i["permission_ceiling"] == "workspace_readonly"
            items.append(i)
        assert not (await client.get("/api/v1/sessions")).json()["items"]
        chosen, peer = items
        fixed = await edit(
            client,
            f"{ROOT}/tasks/{chosen['id']}",
            epoch,
            chosen,
            {"model_ref": "first/inspector"},
            "fix",
        )
        assert fixed.status_code == 200, fixed.text
        current = await settled_placement(app, client, goal, space["id"], chosen["outcome"])
        assert current["id"] == chosen["id"] and current["current_model_ref"] == "first/inspector"
        assert (await client.get(f"{ROOT}/tasks/{peer['id']}")).json()[
            "state"
        ] == "dispatch_blocked"
        peer_path = f"{ROOT}/tasks/{peer['id']}"
        confirmed = await edit(client, peer_path, epoch, peer, {"model_ref": None}, "inherit")
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["settings_revision"] > peer["settings_revision"]
        repeated = await edit(client, peer_path, epoch, peer, {"model_ref": None}, "inherit")
        assert repeated.json() == confirmed.json()
        remaining = await settled_placement(app, client, goal, space["id"], peer["outcome"])
        assert (
            remaining["state"] == "dispatched"
            and remaining["current_model_ref"] == "first/test-model"
        )
        run = await wait_status(client, remaining["run_id"], "succeeded")
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"


async def test_newer_addressed_user_input_keeps_its_source_after_an_earlier_manual_edit(
    tmp_path, monkeypatch
):
    plans = []
    async with dispatch_service(tmp_path, plans, config=configured()) as (app, client, *_):
        space = await register(client, tmp_path / "cargo")
        plans.append({"outcome": "Inspect cargo", "workspace_reference": space["id"]})
        epoch = await allow_dispatch(client)
        with monkeypatch.context() as parked:
            parked.setattr(
                app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
            )
            result = await client.post(
                ROOT + "/objectives",
                headers=key("input"),
                json={
                    "text": f"For {space['id']}: inspect cargo.",
                    "database_epoch": epoch,
                },
            )
            goal = result.json()["objective_id"]
            await wait_plan(client, goal, "proposed")
            (row,) = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
                "items"
            ]
            path = f"{ROOT}/tasks/{row['id']}"
            item = (await client.get(path)).json()
            changed = await edit(
                client, path, epoch, item, {"model_ref": "first/recorder"}, "manual"
            )
            assert changed.status_code == 200
            new = await client.post(
                f"{ROOT}/objectives/{goal}/inputs",
                headers=key("updated"),
                json={
                    "text": f"For {space['id']}: use model first/inspector with high reasoning "
                    "to inspect cargo.",
                    "database_epoch": epoch,
                },
            )
            assert new.status_code == 202, new.text
            await wait_plan(client, goal, "proposed")
            latest = (await client.get(path)).json()
            assert latest["requested_settings"]["model_ref"] == "first/inspector"
            assert latest["settings_revision"] > changed.json()["settings_revision"]
            assert latest["settings_source"] == "original_instruction"
        (live,) = await dispatched(client, goal, 1)
        assert live["id"] == item["id"] and live["current_reasoning_effort"] == "high"


async def test_restore_rechecks_each_addressed_permission_before_accepting_a_new_instruction(
    tmp_path, monkeypatch
):
    plans, quotes = [], []
    async with dispatch_service(
        tmp_path, plans, config=configured(), source_assignments=quotes
    ) as (app, client, *_):
        monkeypatch.setattr(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        )
        writer = await register(client, tmp_path / "west" / "yard", "Yard")
        reader = await register(client, tmp_path / "east" / "office", "Office")
        lines = [
            f"For {writer['id']}: grant workspace write access, record shipments.",
            f"For {reader['id']}: inspect the arrival time.",
        ]
        plans.extend(
            [
                {"outcome": "Record shipments", "workspace_reference": writer["id"]},
                {"outcome": "Inspect arrivals", "workspace_reference": reader["id"]},
            ]
        )
        quotes.extend(claims(lines))
        created = await client.post(
            ROOT + "/objectives",
            headers=key("before-backup"),
            json={"database_epoch": await allow_dispatch(client), "text": "\n".join(lines)},
        )
        goal = created.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        rows = (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()["items"]
        identities = {r["workspace_name"]: r["id"] for r in rows}
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, [], config=configured()) as (_, client, *_):
        path = f"{ROOT}/objectives/{goal}"
        review = (await client.get(path + "/restore-review")).json()
        limits = {r["task_id"]: r.get("permission_ceiling") for r in review["items"]}
        assert limits == {
            identities["Yard"]: "workspace_full",
            identities["Office"]: "workspace_readonly",
        }
        headers = {"If-Match": (await client.get(path)).headers["etag"]}
        denied = await client.post(
            path + "/resume",
            headers={**headers, **key("wrong-scope")},
            json=scoped(review, identities["Office"], "Read the new count.", "workspace_full"),
        )
        assert denied.status_code == 403
        assert not (await client.get("/api/v1/sessions")).json()["items"]
        allowed = await client.post(
            path + "/resume",
            headers={**headers, **key("confirmed")},
            json=scoped(review, identities["Yard"], "Record the new count.", "workspace_full"),
        )
        assert allowed.status_code == 202, allowed.text
        item = await bound(client, identities["Yard"])
        run = await wait_status(client, item["run_id"], "succeeded")
        assert run["execution_limit"]["permission_level"] == "workspace_full"


async def test_upgrade_does_not_reinterpret_a_previously_accepted_readonly_mandate(
    tmp_path, monkeypatch
):
    from zeekagent.modules.storage.internal.persistence.hyperagent import planning

    plans = []
    with monkeypatch.context() as earlier:
        earlier.setattr(planning, "capture_receiver_settings", AsyncMock(return_value=False))
        async with dispatch_service(tmp_path, plans, config=configured()) as (app, client, *_):
            space = await register(client, tmp_path / "yard")
            plans.append({"outcome": "Inspect the boxes", "workspace_reference": space["id"]})
            earlier.setattr(
                app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
            )
            receipt = await client.post(
                ROOT + "/objectives",
                headers=key("before-upgrade"),
                json={
                    "database_epoch": await allow_dispatch(client),
                    "text": f"For {space['id']}: "
                    "use model first/recorder with workspace write access to inspect the boxes.",
                },
            )
            goal = receipt.json()["objective_id"]
            await wait_plan(client, goal, "proposed")
    async with dispatch_service(tmp_path, [], config=configured()) as (_, client, *_):
        (item,) = await dispatched(client, goal, 1)
        run = await wait_status(client, item["run_id"], "succeeded")
        assert item["current_model_ref"] == "first/test-model"
        assert (
            item["permission_ceiling"]
            == run["execution_limit"]["permission_level"]
            == "workspace_readonly"
        )
