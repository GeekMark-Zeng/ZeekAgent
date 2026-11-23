"""Reminder choices affect presentation while original reports and decisions remain accessible."""

import asyncio
import json

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_notifications import page, read
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream

PREFERENCES = ROOT + "/notification-preferences"


async def set_preferences(client, previous, token, **values):
    return await client.patch(
        PREFERENCES,
        json={"database_epoch": previous.json()["database_epoch"], **values},
        headers={**key(token), "If-Match": previous.headers["etag"]},
    )


async def test_global_reminder_preferences_are_partial_versioned_and_survive_restart(tmp_path):
    async with dispatch_service(tmp_path, []) as (_, client, *_, calls):
        previous = await client.get(PREFERENCES)
        assert previous.status_code == 200, previous.text
        state = await client.get(ROOT)
        assert not previous.json()["progress_in_conversation"] and previous.json()["stage_badge"]
        assert previous.headers["etag"] == '"1"'
        for invalid in ({}, {"stage_badge": None}, {"progress_in_conversation": "true"}):
            assert (
                await set_preferences(client, previous, "invalid", **invalid)
            ).status_code == 422
        saved = await set_preferences(client, previous, "quiet", stage_badge=False)
        assert saved.status_code == 200 and saved.headers["etag"] == '"2"'
        assert (
            await set_preferences(client, previous, "quiet", stage_badge=False)
        ).json() == saved.json()
        assert (
            await set_preferences(client, previous, "quiet", stage_badge=True)
        ).status_code == 409
        assert (
            await set_preferences(client, previous, "stale", progress_in_conversation=True)
        ).status_code == 412
        other = await set_preferences(client, saved, "progress", progress_in_conversation=True)
        assert other.status_code == 200 and other.json()["stage_badge"] is False
        assert (await client.get(ROOT)).headers["etag"] == state.headers["etag"] and not calls
    async with dispatch_service(tmp_path, []) as (_, client, *_):
        restored = await client.get(PREFERENCES)
        assert restored.json() == other.json()
        assert (
            await set_preferences(
                client, restored, "old", database_epoch="another-epoch", stage_badge=True
            )
        ).status_code == 409


async def test_silencing_stages_preserves_workspace_results_and_pending_questions(tmp_path):
    ledger = tmp_path / "ledger"
    plan = [
        {"outcome": "Review the ledger", "workspace_reference": str(ledger)},
        {"outcome": "Review the manifest", "workspace_reference": "Missing site"},
    ]
    async with dispatch_service(tmp_path, plan) as (app, client, *_, calls):
        await register(client, ledger)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Review "{ledger}" and Missing site.', "create")
        async with asyncio.timeout(8):
            while True:
                tick = app.state.connections.business.events_committed
                inbox = await page(client, objective_id=goal)
                if {row["purpose"] for row in inbox["items"]} == {"workspace_choice", "stage"}:
                    break
                await tick.wait()
        total_calls = len(calls)
        stage, choice = [
            next(row for row in inbox["items"] if row["purpose"] == p)
            for p in ("stage", "workspace_choice")
        ]
        initial = await client.get(PREFERENCES)
        assert initial.status_code == 200
        quiet = await set_preferences(client, initial, "mute", stage_badge=False)
        assert quiet.status_code == 200
        counts = await page(client, limit=0, include_reminder_count=True)
        assert (counts["unread_count"], counts["reminder_count"]) == (2, 1)
        assert await page(client, objective_id=goal) == inbox
        sources = (await client.get(f"{ROOT}/notifications/{stage['id']}/sources")).json()["items"]
        assert len(sources) == 1 and sources[0]["source"]["kind"] == "message"
        assert (await read(client, choice, epoch, "ack")).status_code == 200
        counts = await page(client, objective_id=goal, limit=0, include_reminder_count=True)
        assert (counts["unread_count"], counts["reminder_count"]) == (1, 0)
        reopened = await set_preferences(client, quiet, "show", stage_badge=True)
        assert reopened.status_code == 200
        assert (await page(client, limit=0, include_reminder_count=True))["reminder_count"] == 1
        current = {row["id"]: row for row in (await page(client))["items"]}
        assert (
            current[choice["id"]]["state"] == "pending"
            and current[stage["id"]]["read_revision"] == 0
        )
        assert len(calls) == total_calls


async def test_latest_progress_refers_to_the_current_workspace_and_never_acknowledges_a_report(
    tmp_path,
):
    project = tmp_path / "stock"
    seen = []

    async def respond(body):
        prompt = json.dumps(body["messages"])
        for message in ("Counted pallets.", "Checked the loading bay." + " Confirmed item." * 18):
            if message not in prompt and message not in seen:
                seen.append(message)
                return tool_stream(
                    [("report_to_coordinator", {"kind": "progress", "summary": message})]
                )
        if "Which bay?" not in prompt:
            return tool_stream([("ask_user", {"prompt": "Which bay?"})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check stock", "workspace_reference": str(project)}],
        main_reply=respond,
    ) as (_, client, *_, calls):
        await register(client, project, name="Harbor Stock")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check "{project}".', "goal")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "waiting_input")
        path = f"{ROOT}/objectives/{goal}/latest-progress-report"
        result = await client.get(path)
        assert result.status_code == 200, result.text
        report = result.json()["report"]
        assert (
            result.json()["objective_id"] == goal
            and report["excerpt"] == seen[-1][:179].rstrip() + "\u2026"
        )
        assert report["workspace_name"] == "Harbor Stock" and report["task_id"] == task["id"]
        original = (
            await client.get(
                f"{ROOT}/tasks/{task['id']}/reports",
                params={"objective_id": goal, "report_id": report["id"]},
            )
        ).json()["items"]
        assert len(original) == 1 and original[0]["summary"] == seen[-1]
        assert all(
            original[0][field] == report[field]
            for field in ("id", "version", "digest", "session_id", "generation")
        )
        before = len(calls)
        assert (await client.get(path.replace(goal, "absent"))).status_code == 404
        notices = await page(client, objective_id=goal)
        assert [r["purpose"] for r in notices["items"]] == ["question"]
        assert notices["unread_count"] == 1 and len(calls) == before
        owner = await client.get(f"{ROOT}/objectives/{goal}")
        stopped = await client.post(
            f"{ROOT}/objectives/{goal}/stop",
            json={"database_epoch": epoch},
            headers={**key("stop"), "If-Match": owner.headers["etag"]},
        )
        assert stopped.status_code == 202
        assert (await client.get(path)).json()["report"] is None
