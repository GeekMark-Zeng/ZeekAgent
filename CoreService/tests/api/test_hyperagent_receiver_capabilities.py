"""A file delivery needs a capable receiver before a new native execution can start."""

import asyncio

import pytest

from tests.api.test_artifacts import upload
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_execution_settings import edit
from tests.api.test_hyperagent_live_adoptions import start_private
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import document, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import schema_name


async def settled_placement(app, client, goal, workspace, outcome=None):
    async with asyncio.timeout(8):
        while True:
            pulse = app.state.connections.business.events_committed
            for row in await task_rows(client, goal):
                if (
                    row["workspace_id"] == workspace
                    and (not outcome or row["outcome"] == outcome)
                    and row["state"]
                    in {
                        "dispatch_blocked",
                        "dispatched",
                    }
                ):
                    return (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
            await pulse.wait()


@pytest.mark.parametrize("incompatible", ["primary", "fallback"])
async def test_initial_file_delivery_checks_main_and_fallback_capabilities(tmp_path, incompatible):
    plans = []
    config = document()
    primary = config["providers"]["first"]["definition"]
    tools_model = primary["model_profiles"][0]
    primary["model_profiles"].append(dict(tools_model, name="text-only", tool_calling=False))
    if incompatible == "fallback":
        primary["fallback_model_refs"] = ["first/text-only"]
    chosen = "first/text-only" if incompatible == "primary" else "first/test-model"
    workspace_calls = []

    async def reply(body):
        workspace_calls.append(body["model"])
        return chat_stream()

    async with dispatch_service(
        tmp_path, plans, config=config, main_reply=reply, dependencies=[link(0, 1, "Cargo format")]
    ) as (app, client, *_):
        first = await register(client, tmp_path / "departures" / "api", "Departures")
        second = await register(client, tmp_path / "arrivals" / "web", "Arrivals")
        plans.extend(
            [
                {"outcome": "Publish the cargo format", "workspace_reference": first["id"]},
                {"outcome": "Read the cargo format", "workspace_reference": second["id"]},
            ]
        )
        epoch = await allow_dispatch(client)
        instruction = {
            "database_epoch": epoch,
            "text": "Publish the Cargo format and use it in the arrivals app.",
            "execution_settings": {"model_ref": chosen, "permission_level": "workspace_full"},
            "file_handoffs": [
                {
                    "producer_workspace_id": first["id"],
                    "recipient_workspace_id": second["id"],
                    "required_result": "Cargo format",
                    "path": "cargo.json",
                }
            ],
        }
        response = await client.post(ROOT + "/objectives", headers=key("cargo"), json=instruction)
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        task = await settled_placement(app, client, goal, first["id"])
        assert task["state"] == "dispatch_blocked", task
        assert task["dispatch_reason"] == "receiver_tool_calling_required"
        assert not task.get("session_id") and not workspace_calls
        assert not (await client.get("/api/v1/sessions")).json()["items"]
        peers = await task_rows(client, goal)
        assert (
            next(row for row in peers if row["workspace_id"] == second["id"])["state"]
            == "waiting_dependency"
        )
        if incompatible == "primary":
            path = f"{ROOT}/tasks/{task['id']}"
            result = await edit(client, path, epoch, task, {"model_ref": "first/test-model"}, "fix")
            assert result.status_code == 200, result.text
            async with asyncio.timeout(8):
                while True:
                    pulse = app.state.connections.business.events_committed
                    current = (await client.get(path)).json()
                    if current.get("run_id"):
                        break
                    await pulse.wait()
            assert current["id"] == task["id"] and current["state"] == "dispatched"


async def test_incapable_live_receiver_keeps_its_original_run_and_messages(tmp_path, monkeypatch):
    plans = []
    async with dispatch_service(tmp_path, plans, dependencies=[link(0, 1, "Cargo format")]) as (
        app,
        client,
        *_,
    ):
        first = await register(client, tmp_path / "one" / "api", "API")
        second = await register(client, tmp_path / "two" / "client", "Client")
        epoch = await allow_dispatch(client)

        async def park(*args, **kwargs):
            return None

        with monkeypatch.context() as parked:
            parked.setattr(app.state.runs, "claim", park)
            native = await start_private(client, first, "PRIVATE_ORIGINAL_87")
            plans.extend(
                [
                    {"outcome": "Publish Cargo format", "workspace_reference": native},
                    {"outcome": "Consume Cargo format", "workspace_reference": second["id"]},
                ]
            )
            command = (
                f"Continue {native}: publish Cargo format.\n"
                f"For {second['id']}: consume Cargo format."
            )
            reply = await client.post(
                ROOT + "/objectives",
                headers=key("live"),
                json={
                    "database_epoch": epoch,
                    "text": command,
                    "file_handoffs": [
                        {
                            "producer_workspace_id": first["id"],
                            "recipient_workspace_id": second["id"],
                            "required_result": "Cargo format",
                            "path": "cargo.json",
                        }
                    ],
                },
            )
            assert reply.status_code == 202, reply.text
            goal = reply.json()["objective_id"]
            await wait_plan(client, goal, "proposed")
            pending = (await client.get(f"/api/v1/runs/{native}")).json()
            assert pending.get("pending_hyper_adoption") and pending["status"] == "queued"
        app.state.dispatcher.notify()
        task = await settled_placement(app, client, goal, first["id"])
        assert (
            task["state"] == "dispatch_blocked"
            and task["dispatch_reason"] == "receiver_tool_calling_required"
        )
        run = await wait_status(client, native, "succeeded")
        assert not run.get("execution_limit") and not run.get("pending_hyper_adoption")
        assert not task.get("run_id")
        session = run["session_id"]
        messages = (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"]
        assert all(m["role"] != "coordinator" for m in messages)
        assert len((await client.get(f"/api/v1/sessions/{session}/runs")).json()["items"]) == 1


@pytest.mark.parametrize("role", ["producer", "recipient"])
async def test_unrelated_text_task_in_the_same_workspace_needs_no_handoff_tools(tmp_path, role):
    plans, claims, inputs = [], [], []
    async with dispatch_service(
        tmp_path, plans, dependencies=[link(0, 1, "Manifest")], source_assignments=claims
    ) as (app, client, _, _, model_calls):
        source = await register(client, tmp_path / "south" / "depot", "South")
        dest = await register(client, tmp_path / "north" / "depot", "North")
        observer = source if role == "producer" else dest
        for index, (w, outcome) in enumerate(
            [
                (source, "Publish manifest"),
                (dest, "Read manifest"),
                (observer, "Summarize TIDE_ONLY_52"),
            ]
        ):
            line = f"For {w['id']}: {outcome}."
            inputs.append(line)
            plans.append({"outcome": outcome, "workspace_reference": w["id"]})
            claims.append(
                dict(input_revision=1, quote=line, owner_index=index, participant_indices=[index])
            )
        epoch = await allow_dispatch(client)
        result = await client.post(
            ROOT + "/objectives",
            headers=key("distinct-work"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(inputs),
                "file_handoffs": [
                    {
                        "producer_workspace_id": source["id"],
                        "recipient_workspace_id": dest["id"],
                        "path": "cargo.json",
                        "required_result": "Manifest",
                    }
                ],
            },
        )
        assert result.status_code == 202, result.text
        goal = result.json()["objective_id"]
        task = await settled_placement(app, client, goal, observer["id"], "Summarize TIDE_ONLY_52")
        assert task["state"] == "dispatched", task
        await wait_status(client, task["run_id"], "succeeded")
        projected = [
            p for p in model_calls if "TIDE_ONLY_52" in p and "Propose the outcomes" not in p
        ]
        assert projected and all("cargo.json" not in p for p in projected)
        author = await settled_placement(app, client, goal, source["id"], "Publish manifest")
        assert author["dispatch_reason"] == "receiver_tool_calling_required"


@pytest.mark.parametrize(
    ("model", "reason"),
    [
        ("no-images", "receiver_vision_required"),
        ("jpeg-only", "receiver_image_format_unsupported"),
    ],
)
async def test_continuing_an_image_task_checks_the_selected_model_before_reusing_the_turn(
    tmp_path, model, reason
):
    config = document()
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    profiles.append(dict(profiles[0], name="no-images", vision=False, image_media_types=[]))
    profiles.append(
        dict(profiles[0], name="jpeg-only", vision=True, image_media_types=["image/jpeg"])
    )
    plans = [{"outcome": "Review the original photo again", "workspace_reference": None}]

    async def reply_for_empty_project(body):
        if schema_name(body) == "VerificationReport":
            blocked = report("blocked")
            blocked.update(summary="No local file supports this review.", dependency_paths=[])
            return json_stream(blocked)
        return chat_stream()

    async with dispatch_service(
        tmp_path, plans, config=config, main_reply=reply_for_empty_project
    ) as (app, client, _, _, calls):
        workspace = await register(client, tmp_path / "photos")
        photo = await upload(client)
        assert photo.status_code == 201, photo.text
        original = await client.post(
            "/api/v1/sessions",
            headers=key("photo"),
            json={
                "workspace_id": workspace["id"],
                "execution_mode": "trusted_local",
                "input": {
                    "content_blocks": [
                        {"type": "text", "text": "Check the harbor picture."},
                        {"type": "image", "artifact_id": photo.json()["id"]},
                    ]
                },
            },
        )
        assert original.status_code == 201, original.text
        prior = await wait_status(client, original.json()["run"]["run_id"], "succeeded")
        epoch = await allow_dispatch(client)
        body = {
            "database_epoch": epoch,
            "text": f"Continue {prior['id']}: review PHOTO_BERTH_23.",
            "execution_settings": {"model_ref": f"first/{model}"},
        }
        reply = await client.post(ROOT + "/objectives", headers=key("continue-image"), json=body)
        assert reply.status_code == 202, reply.text
        goal = reply.json()["objective_id"]
        task = await settled_placement(app, client, goal, workspace["id"])
        assert (task["state"], task.get("dispatch_reason")) == ("dispatch_blocked", reason)
        session_path = f"/api/v1/sessions/{prior['session_id']}/runs"
        assert [r["id"] for r in (await client.get(session_path)).json()["items"]] == [prior["id"]]
        assert not any("PHOTO_BERTH_23" in p and "Propose the outcomes" not in p for p in calls)
        corrected = await edit(
            client,
            f"{ROOT}/tasks/{task['id']}",
            epoch,
            task,
            {"model_ref": "first/test-model"},
            "back-to-vision",
        )
        assert corrected.status_code == 200, corrected.text
        (fixed,) = await dispatched(client, goal, 1)
        await wait_status(client, fixed["run_id"], "succeeded")
        assert fixed["id"] == task["id"] and fixed["development_id"] == prior["development_id"]
        if model == "no-images":
            # A successful run can still have a paused development with missing evidence.
            # End it explicitly before targeting the same session for unrelated work.
            developments = f"/api/v1/sessions/{prior['session_id']}/developments"
            (pending,) = (await client.get(developments)).json()["items"]
            assert pending["id"] == prior["development_id"] and pending["status"] == "paused"
            settled = await client.post(
                f"/api/v1/developments/{pending['id']}/abandon",
                headers={**key("settle-photo"), "If-Match": f'"{pending["revision"]}"'},
                json={},
            )
            assert settled.status_code == 200 and settled.json()["status"] == "cancelled"
            plans[:] = [{"outcome": "Inspect TIDE_TABLE_62", "workspace_reference": None}]
            offset = len(calls)
            command = f"Start a new task in session {prior['session_id']}: inspect TIDE_TABLE_62."
            fresh = await client.post(
                ROOT + "/objectives",
                headers=key("independent-text"),
                json={**body, "text": command},
            )
            assert fresh.status_code == 202, fresh.text
            (other,) = await dispatched(client, fresh.json()["objective_id"], 1)
            await wait_status(client, other["run_id"], "succeeded")
            assert (
                other["session_id"] == prior["session_id"]
                and other["development_id"] != prior["development_id"]
            )
            sent = [
                p
                for p in calls[offset:]
                if "TIDE_TABLE_62" in p and "Propose the outcomes" not in p
            ]
            assert sent and all("data:image/" not in p for p in sent)
