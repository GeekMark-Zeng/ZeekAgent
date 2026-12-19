"""Exercise new workspace executions and stale source versions through public entry points."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_task_controls import change
from tests.integration.test_models import chat_stream
from tests.runtime.test_replays import create_replay
from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import CheckpointService
from zeekagent.adapters.engines.langgraph.agent.api.replays import ReplayService
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import seats


@pytest.mark.parametrize("operation", ["retry", "replay"])
async def test_late_native_admission_cannot_outlive_two_work_item_controls(
    tmp_path, monkeypatch, operation
):
    root = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"outcome": "Inspect the ledger", "workspace_reference": str(root)}]
    ) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{root}".', "start")
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        detail = (await client.get(path)).json()
        source = await wait_status(client, detail["run_id"], "succeeded")
        run_url = "/api/v1/runs/" + source["id"]
        payload = {
            "expected_version": source["version"],
            "expected_generation": source["generation"],
        }
        pending = None
        release = asyncio.Event()
        try:
            if operation == "replay":
                checkpoints = await client.get(
                    f"/api/v1/sessions/{source['session_id']}/checkpoints"
                )
                point = next(row for row in checkpoints.json()["items"] if row["superstep"] == 0)
                payload["checkpoint_ref"] = point["checkpoint_ref"]
                preview = await client.post(
                    run_url + "/resume-previews",
                    json={
                        "expected_generation": source["generation"],
                        "checkpoint_ref": point["checkpoint_ref"],
                    },
                    headers={**key("preview"), "If-Match": f'"{source["version"]}"'},
                )
                assert preview.status_code == 201, preview.text
                payload.update(
                    action="replay",
                    preview_id=preview.json()["id"],
                    impact_digest=preview.json()["impact_digest"],
                )
            else:
                entered = asyncio.Event()
                prepare = app.state.runs.prepare_configuration

                async def held(*args, **kwargs):
                    configuration = await prepare(*args, **kwargs)
                    entered.set()
                    await release.wait()
                    return configuration

                monkeypatch.setattr(app.state.runs, "prepare_configuration", held)
                pending = asyncio.create_task(
                    client.post(
                        f"/api/v1/turns/{source['turn_id']}/runs",
                        json={"retry_of_run_id": source["id"]},
                        headers=key("retry"),
                    )
                )
                await asyncio.wait_for(entered.wait(), 5)
            assert (await change(client, path, "pause", epoch, "pause")).status_code == 202
            assert (await change(client, path, "resume", epoch, "resume")).status_code == 202
        finally:
            release.set()
        result = (
            await pending
            if pending
            else await client.post(
                run_url + "/resume",
                json=payload,
                headers={**key("admit"), "If-Match": f'"{source["version"]}"'},
            )
        )
        assert result.status_code == 409, result.text
        assert result.json()["error"]["details"]["reason"] == "managed_control_changed"
        assert (await client.get(path)).json()["run_id"] == source["id"]


async def test_managed_checkpoint_replay_remains_under_the_original_work_item(tmp_path):
    root = tmp_path / "project"
    async with dispatch_service(
        tmp_path, [{"outcome": "Review the ledger", "workspace_reference": str(root)}]
    ) as (app, client, *_):
        await register(client, root)
        goal = await accepted(client, await allow_dispatch(client), f'Review "{root}".', "review")
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        detail = (await client.get(path)).json()
        await wait_status(client, detail["run_id"], "succeeded")
        service = ReplayService(
            app.state.runs,
            CheckpointService(app.state.connections.business, app.state.connections.saver),
            app.state.working_copies,
        )
        original = await app.state.runs.get(detail["run_id"])
        point = next(
            p
            for p in (await service.checkpoints.page(original.session_id, limit=100)).items
            if p.superstep == 0
        )
        replay = await create_replay(service, original, point)
        assert (
            replay.origin_run_id == original.id
            and replay.execution_limit.id != original.execution_limit.id
        )
        assert (await client.get(path)).json()["run_id"] == replay.id
        await wait_status(client, replay.id, "succeeded")


async def test_retrying_a_managed_turn_replaces_only_its_current_assignment(tmp_path):
    project = tmp_path / "source"
    proposals = [{"outcome": "Review the source file", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        await register(client, project, "Source")
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("objective"),
            json={"database_epoch": epoch, "text": f'Review the source file in "{project}".'},
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        task = await wait_task(app, client, goal, "dispatched")
        task_url = f"{ROOT}/tasks/{task['id']}"
        original = (await client.get(task_url)).json()
        first = await wait_status(client, original["run_id"], "succeeded")
        retry_url = f"/api/v1/turns/{first['turn_id']}/runs"
        retry = {"json": {"retry_of_run_id": first["id"]}, "headers": key("revise-source")}
        accepted = await client.post(retry_url, **retry)
        assert accepted.status_code == 202, accepted.text
        second_id = accepted.json()["run_id"]
        current = (await client.get(task_url)).json()
        assert current["run_id"] == second_id and current["run_id"] != original["run_id"]
        assert (current["session_id"], current["development_id"]) == (
            original["session_id"],
            original["development_id"],
        )
        second = await wait_status(client, second_id, "succeeded")
        assert (
            first["execution_limit"]["work_item_id"]
            == second["execution_limit"]["work_item_id"]
            == task["id"]
        )
        assert first["execution_limit"]["id"] != second["execution_limit"]["id"]
        assert (await client.post(retry_url, **retry)).json() == accepted.json()
        stale = await client.post(retry_url, json=retry["json"], headers=key("retry-superseded"))
        assert stale.status_code == 409, stale.text
        assert (await client.get(task_url)).json()["run_id"] == second_id


async def test_a_retried_work_item_waits_for_the_original_dispatch_window(tmp_path, monkeypatch):
    project = tmp_path / "ledger"
    plan = [{"outcome": "Review this ledger", "workspace_reference": str(project)}]
    entered, release = asyncio.Event(), asyncio.Event()

    async def reply(body):
        if "Hold the second review" in json.dumps(body["messages"]):
            entered.set()
            await release.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plan, capacity=3, main_reply=reply) as (app, client, *_):
        await register(client, project, "Ledger")
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, f'Start a review in "{project}".', "first")
        first = await wait_task(app, client, goal, "dispatched")
        task_url = f"{ROOT}/tasks/{first['id']}"
        detail = (await client.get(task_url)).json()
        run = await wait_status(client, detail["run_id"], "succeeded")
        await accepted(client, epoch, f'Hold the second review in "{project}".', "second")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            # Keep the dispatcher at its claim boundary while explicitly checking the same gate.
            claim = app.state.runs.claim

            async def parked(*args, **kwargs):
                return None

            with monkeypatch.context() as paused:
                paused.setattr(app.state.runs, "claim", parked)
                retried = await client.post(
                    f"/api/v1/turns/{run['turn_id']}/runs",
                    json={"retry_of_run_id": run["id"]},
                    headers=key("queue-retry"),
                )
                assert retried.status_code == 202, retried.text
                new_run = retried.json()["run_id"]
                assert (await client.get(task_url)).json()["run_id"] == new_run
                async with app.state.connections.engine.connect() as conn:
                    occupied, _ = await seats(conn)
                    assert occupied == 1
                assert await claim("capacity-probe", kind="managed") is None
                assert (await client.get(f"/api/v1/runs/{new_run}")).json()["status"] == "queued"
        finally:
            release.set()
        assert (await wait_status(client, new_run, "succeeded"))["id"] == new_run
