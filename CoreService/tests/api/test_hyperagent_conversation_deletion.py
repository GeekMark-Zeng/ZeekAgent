"""A retired coordinator chat cannot be reopened or receive work."""

import asyncio

from tests.api.test_hyperagent_conversations import submit
from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_notifications import page
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_receiver_instructions import dispatched
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


async def delete_chat(client, chat, epoch, request_key, *, updated_at=None):
    return await client.delete(
        f"{ROOT}/conversations/{chat['id']}",
        params={"database_epoch": epoch, "updated_at": updated_at or chat["updated_at"]},
        headers=key(request_key),
    )


async def test_deleting_a_chat_removes_all_its_goals_and_keeps_other_chats_after_restart(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        first = (await submit(client, epoch, "first", "Inspect release documentation.")).json()
        original = (await client.get(f"{ROOT}/objectives/{first['objective_id']}")).json()
        target = original["conversation_id"]
        second = (
            await submit(client, epoch, "second", "Inspect choices.", conversation_id=target)
        ).json()
        other = (await submit(client, epoch, "other", "Inspect separate invoice.")).json()
        chat = (await client.get(f"{ROOT}/conversations/{target}")).json()
        assert chat["objective_count"] == 2
        deleted = await delete_chat(client, chat, epoch, "delete")
        assert deleted.status_code == 204, deleted.text
        assert (await delete_chat(client, chat, epoch, "delete")).status_code == 204
        assert (await client.get(f"{ROOT}/conversations/{target}/turns")).status_code == 404
        assert (
            await submit(client, epoch, "reopen", "Continue.", conversation_id=target)
        ).status_code == 404
        for goal in (first, second):
            path = f"{ROOT}/objectives/{goal['objective_id']}"
            assert (await client.get(path)).status_code == 404
            assert (await client.get(path + "/inputs")).status_code == 404

    restarted = create_app(settings, start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as client:
        response = await client.get(ROOT + "/objectives")
        assert {r["id"] for r in response.json()["items"]} == {other["objective_id"]}
        chats = (await client.get(ROOT + "/conversations")).json()["items"]
        assert len(chats) == 1 and chats[0]["latest_objective_id"] == other["objective_id"]


async def test_deletion_waits_for_running_work_and_preserves_workspace_and_original_reply(tmp_path):
    source = tmp_path / "ledger"
    plan = [
        {"outcome": "Inspect the ledger", "workspace_reference": str(source)},
        {"outcome": "Inspect missing site", "workspace_reference": "Missing site"},
    ]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (app, client, release, *_):
        await register(client, source)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{source}" and Missing site.', "inspect")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(
            client, task["run_id"], "running", database=app.state.connections.business
        )
        parent = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        url = f"{ROOT}/conversations/{parent['conversation_id']}"
        chat = (await client.get(url)).json()
        blocked = await delete_chat(client, chat, epoch, "remove")
        assert blocked.status_code == 409
        assert blocked.json()["error"]["details"]["reason"] == "coordination_conversation_busy"
        assert (await client.get(url)).status_code == 200
        assert (await client.get(f"/api/v1/runs/{task['run_id']}")).json()["status"] == "running"
        release.set()
        await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        database = app.state.connections.business
        async with asyncio.timeout(8):
            while True:
                changed = database.events_committed
                notices = (await page(client, objective_id=goal))["items"]
                stage = next((row for row in notices if row["purpose"] == "stage"), None)
                if stage:
                    break
                await changed.wait()
        stage_url = f"{ROOT}/notifications/{stage['id']}/sources"
        (member,) = (await client.get(stage_url)).json()["items"]
        reply = member["source"]
        assert reply["label"], reply

        assert (await delete_chat(client, chat, "old-database", "old")).status_code == 409
        stale = await delete_chat(client, chat, epoch, "stale", updated_at="2020-01-01T00:00:00Z")
        assert stale.status_code == 412
        assert (await delete_chat(client, chat, epoch, "remove")).status_code == 204
        assert (await page(client, unread_only=True))["items"] == []
        assert (await page(client, limit=0))["unread_count"] == 0
        assert (await client.get(stage_url)).status_code == 404
        assert (await client.get(f"/api/v1/sessions/{task['session_id']}")).status_code == 200
        assert (await client.get(f"/api/v1/runs/{task['run_id']}")).json()["status"] == "succeeded"
        messages = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()
        assert reply["id"] in {m["id"] for m in messages["items"]}
