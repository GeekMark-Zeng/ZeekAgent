"""An explicit user selection transfers new work to the original native task."""

import asyncio

import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements
from zeekagent.domain.errors import ErrorCode, ServiceError


async def ordinary(client, workspace, title, *, strategy=None):
    response = await client.post(
        "/api/v1/sessions",
        headers=key(title),
        json={
            "workspace_id": workspace["id"],
            "input": {"content_blocks": [{"type": "text", "text": title}]},
            "execution_mode": "trusted_local",
            "permission_level": "workspace_readonly",
            **({"verification_strategy": strategy} if strategy else {}),
        },
    )
    assert response.status_code == 201, response.text
    return await wait_status(client, response.json()["run"]["run_id"], "succeeded")


async def candidates(client, workspace):
    response = await client.get(ROOT + "/adoption-candidates", params={"workspace_id": workspace})
    assert response.status_code == 200, response.text
    return response.json()["items"]


@pytest.mark.parametrize("original_policy", ["standard", "goal"])
async def test_adoption_continues_the_selected_native_development_once(tmp_path, original_policy):
    plan = [{"outcome": "Review the amber report", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, tmp_path / "amber")
        private = await ordinary(
            client, workspace, "Analyze existing project notes", strategy=original_policy
        )
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("objective"),
            json={
                "database_epoch": epoch,
                "text": "Review the amber report.",
                "execution_settings": {
                    "permission_level": "full",
                    "verification_strategy": "standard" if original_policy == "goal" else "goal",
                },
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        objective = await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        (source,) = await candidates(client, workspace["id"])
        assert source["run_id"] == private["id"]
        assert source["development_id"] == private["development_id"]
        endpoint = f"{ROOT}/objectives/{goal}/adoptions"
        body = {
            "database_epoch": epoch,
            "resolution_id": target["id"],
            "run_id": source["run_id"],
            "source_version": source["source_version"],
        }
        first, replay = await asyncio.gather(
            *(client.post(endpoint, headers=edit("adopt", target), json=body) for _ in range(2))
        )
        assert first.status_code == replay.status_code == 200, first.text
        assert first.json() == replay.json()
        (item,) = await dispatched(client, goal, 1)
        assert item["session_id"] == private["session_id"]
        assert item["development_id"] == private["development_id"]
        assert item["execution"]["verification_strategy"] == original_policy
        assert item["run_id"] != private["id"]
        managed = await wait_status(client, item["run_id"], "succeeded")
        activity = await client.get(
            ROOT + "/tasks", params={"conversation_id": objective["conversation_id"]}
        )
        assert activity.status_code == 200, activity.text
        (linked,) = activity.json()["items"]
        assert (linked["id"], linked["activity"]) == (item["id"], "execution_finished")
        instructions = await client.get(
            f"{ROOT}/tasks/{linked['id']}/instructions", params={"objective_id": goal}
        )
        assert instructions.status_code == 200, instructions.text
        assert [receipt["text"] for receipt in instructions.json()["items"]] == [
            "Review the amber report"
        ]
        assert managed["execution_limit"]["work_item_id"] == item["id"]
        assert managed["execution_limit"]["permission_level"] == "workspace_readonly"
        assert managed["execution_limit"]["authorized_permission"] == "workspace_readonly"
        original = (await client.get(f"/api/v1/runs/{private['id']}")).json()
        assert "execution_limit" not in original and original == private
        assert await candidates(client, workspace["id"]) == []
        sessions = (await client.get("/api/v1/sessions")).json()["items"]
        assert [s["id"] for s in sessions] == [private["session_id"]]
        turns = (await client.get(f"/api/v1/sessions/{private['session_id']}/runs")).json()["items"]
        assert {r["id"] for r in turns} == {private["id"], managed["id"]}


async def test_changed_native_execution_prevents_registration_or_fallback(tmp_path):
    plan = [{"outcome": "Review inventory", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, tmp_path / "inventory")
        private = await ordinary(client, workspace, "Inspect inventory")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Review inventory.", "objective")
        await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        (source,) = await candidates(client, workspace["id"])
        continued = await client.post(
            f"/api/v1/sessions/{private['session_id']}/turns",
            headers=key("local-update"),
            json={
                "input": {"content_blocks": [{"type": "text", "text": "Count one more item."}]},
                "development_action": "continue",
                "development_id": private["development_id"],
            },
        )
        assert continued.status_code == 202, continued.text
        await wait_status(client, continued.json()["run_id"], "succeeded")
        result = await client.post(
            f"{ROOT}/objectives/{goal}/adoptions",
            headers=edit("stale", target),
            json={
                "database_epoch": epoch,
                "resolution_id": target["id"],
                "run_id": source["run_id"],
                "source_version": source["source_version"],
            },
        )
        assert result.status_code == 409 and result.json()["error"]["details"]["reason"] == (
            "adoption_source_changed"
        )
        assert (await placements(client, goal))["items"] == [target]
        assert (await client.get(ROOT + "/tasks", params={"objective_id": goal})).json()[
            "items"
        ] == []


async def test_late_failure_of_replaced_dispatch_cannot_strand_the_adopted_item(
    tmp_path, monkeypatch
):
    root = tmp_path / "ledger"
    plan = [{"outcome": "Review the ledger", "workspace_reference": str(root)}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        workspace = await register(client, root)
        private = await ordinary(client, workspace, "Check ledger history")
        (source,) = await candidates(client, workspace["id"])
        epoch = await allow_dispatch(client)
        preparing, release = asyncio.Event(), asyncio.Event()

        async def slow_failure(request):
            preparing.set()
            await release.wait()
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The old preparation failed.", 409)

        monkeypatch.setattr(app.state.session_starts, "prepare_first", slow_failure)
        goal = await accepted(client, epoch, f'Review the ledger in "{root}".', "objective")
        try:
            await asyncio.wait_for(preparing.wait(), 8)
            (target,) = (await placements(client, goal))["items"]
            assert target["state"] == "registered" and not target.get("instruction_received")
            response = await client.post(
                f"{ROOT}/objectives/{goal}/adoptions",
                headers=edit("choose", target),
                json={
                    "database_epoch": epoch,
                    "resolution_id": target["id"],
                    "run_id": source["run_id"],
                    "source_version": source["source_version"],
                },
            )
            assert response.status_code == 200, response.text
        finally:
            release.set()
        (item,) = await dispatched(client, goal, 1)
        assert item["development_id"] == private["development_id"]
        await wait_status(client, item["run_id"], "succeeded")


async def test_only_one_objective_can_adopt_the_same_native_development(tmp_path):
    plan = [{"outcome": "Reconcile the ledger", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, tmp_path / "ledger")
        private = await ordinary(client, workspace, "Inspect private records")
        epoch = await allow_dispatch(client)
        (source,) = await candidates(client, workspace["id"])
        requests = []
        for token in ("first", "second"):
            goal = await accepted(client, epoch, "Reconcile the ledger.", token)
            await wait_plan(client, goal, "proposed")
            (target,) = (await placements(client, goal))["items"]
            requests.append(
                (
                    f"{ROOT}/objectives/{goal}/adoptions",
                    edit(token + "-adopt", target),
                    {
                        "database_epoch": epoch,
                        "resolution_id": target["id"],
                        "run_id": source["run_id"],
                        "source_version": source["source_version"],
                    },
                )
            )
        responses = await asyncio.gather(
            *(client.post(p, headers=h, json=b) for p, h, b in requests)
        )
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner = next(r.json()["objective_id"] for r in responses if r.status_code == 200)
        (item,) = await dispatched(client, winner, 1)
        assert item["session_id"] == private["session_id"]
        await wait_status(client, item["run_id"], "succeeded")
        assert len((await client.get(ROOT + "/tasks")).json()["items"]) == 1


async def test_adoption_respects_the_workspaces_offered_for_an_ambiguous_outcome(tmp_path):
    plan = [{"outcome": "Check invoices", "workspace_reference": "Ledger"}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        east = await register(client, tmp_path / "east" / "project", "Ledger")
        west = await register(client, tmp_path / "west" / "project", "Ledger")
        elsewhere = await register(client, tmp_path / "elsewhere" / "project", "Archive")
        allowed = await ordinary(client, east, "Review ledger notes")
        await ordinary(client, elsewhere, "Archive private notes")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Check invoices for Ledger.", "objective")
        await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        assert {w["id"] for w in target["candidates"]} == {east["id"], west["id"]}
        offered = await client.get(
            ROOT + "/adoption-candidates", params={"resolution_id": target["id"]}
        )
        assert [row["run_id"] for row in offered.json()["items"]] == [allowed["id"]]
        (foreign,) = await candidates(client, elsewhere["id"])
        rejected = await client.post(
            f"{ROOT}/objectives/{goal}/adoptions",
            headers=edit("wrong-workspace", target),
            json={
                "database_epoch": epoch,
                "resolution_id": target["id"],
                "run_id": foreign["run_id"],
                "source_version": foreign["source_version"],
            },
        )
        assert rejected.status_code == 409
        assert (await placements(client, goal))["items"] == [target]


async def test_user_can_reselect_the_latest_execution_after_a_queued_source_changes(tmp_path):
    plan = [{"outcome": "Finish the inventory", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        workspace = await register(client, tmp_path / "inventory")
        native = await ordinary(client, workspace, "Review inventory history")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Finish the inventory.", "objective")
        await wait_plan(client, goal, "proposed")

        async def scheduling(enabled):
            state = await client.get(ROOT)
            response = await client.patch(
                ROOT,
                headers={**key(str(enabled)), "If-Match": state.headers["etag"]},
                json={"database_epoch": epoch, "dispatch_enabled": enabled},
            )
            assert response.status_code == 200, response.text

        async def choose(token):
            (target,) = (await placements(client, goal))["items"]
            (source,) = await candidates(client, workspace["id"])
            response = await client.post(
                f"{ROOT}/objectives/{goal}/adoptions",
                headers=edit(token, target),
                json={
                    "database_epoch": epoch,
                    "resolution_id": target["id"],
                    "run_id": source["run_id"],
                    "source_version": source["source_version"],
                },
            )
            assert response.status_code == 200, response.text
            return response.json()

        await scheduling(False)
        registered = await choose("original-choice")
        next_turn = await client.post(
            f"/api/v1/sessions/{native['session_id']}/turns",
            headers=key("update"),
            json={
                "input": {"content_blocks": [{"type": "text", "text": "Inspect one more line."}]},
                "development_action": "continue",
                "development_id": native["development_id"],
            },
        )
        assert next_turn.status_code == 202, next_turn.text
        latest = await wait_status(client, next_turn.json()["run_id"], "succeeded")
        await scheduling(True)
        async with asyncio.timeout(8):
            while True:
                task = (await client.get(f"{ROOT}/tasks/{registered['work_item_id']}")).json()
                if task["state"] == "dispatch_blocked":
                    break
                await asyncio.sleep(0.03)
        assert task["session_id"] is None
        updated = await choose("new-choice")
        assert updated["adoption_run_id"] == latest["id"]
        assert registered["work_item_id"] == updated["work_item_id"]
        (item,) = await dispatched(client, goal, 1)
        assert item["development_id"] == native["development_id"]
        await wait_status(client, item["run_id"], "succeeded")
