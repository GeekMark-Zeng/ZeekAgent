"""Exercise new workspace executions and stale source versions through public entry points."""

import asyncio
import json

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.integrations.test_models import chat_stream
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import seats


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
