"""Operate on one managed responsibility through public APIs and native workspace execution."""

import asyncio
import json

import pytest
from sqlalchemy import func, select

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.adapters.storage.api.tables import events
from zeekagent.domain.resources import SessionCreate


async def wait_activity(app, client, path, activity):
    async with asyncio.timeout(10):
        while True:
            changed = app.state.connections.business.events_committed
            item = (await client.get(path)).json()
            if item["activity"] == activity:
                return item
            await changed.wait()


async def test_paused_queued_run_leaves_the_last_seat_to_a_sibling(tmp_path, monkeypatch):
    root = tmp_path / "project"
    plan = [
        {"outcome": f"Inspect part {index}", "workspace_reference": str(root)} for index in range(2)
    ]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client, window=1)
        actual_claim = app.state.runs.claim

        async def parked(*args, **kwargs):
            return None

        with monkeypatch.context() as paused:
            paused.setattr(app.state.runs, "claim", parked)
            goal = await accepted(client, epoch, f'Check both parts in "{root}".', "parts")
            first = await wait_task(app, client, goal, "dispatched")
            other = next(i for i in await task_rows(client, goal) if i["id"] != first["id"])
            path = f"{ROOT}/tasks/{first['id']}"
            queued = (await client.get(path)).json()["run_id"]
            assert (await change(client, path, "pause", epoch, "pause-first")).status_code == 202
            assert await actual_claim("probe", kind="managed") is None
        app.state.dispatcher.notify()
        await wait_activity(app, client, f"{ROOT}/tasks/{other['id']}", "execution_finished")
        assert (await client.get("/api/v1/runs/" + queued)).json()["status"] == "queued"
        assert (await change(client, path, "resume", epoch, "resume-first")).status_code == 202
        settled = await wait_activity(app, client, path, "execution_finished")
        assert settled["run_id"] == queued


async def test_resume_publishes_work_already_verified_while_followup_was_paused(tmp_path):
    root = tmp_path / "project"
    text = f'Write a guide in "{root}".'
    report = submission()
    report["report"]["acceptance_items"][0].update(requirement=text, evidence_kind="inspection")
    replies = iter(
        [
            tool_stream([("write_file", {"path": "guide.md", "content": "Inspect the ledger."})]),
            tool_stream([("read_file", {"path": "guide.md"})]),
            tool_stream([("submit_verification", report)]),
            chat_stream(),
        ]
    )

    async def respond(_):
        return next(replies)

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Write a ledger guide", "workspace_reference": str(root)}],
        source_assignments=[
            dict(input_revision=1, quote=text, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
        hold_execution=True,
    ) as (app, client, release, invoked, calls):
        await register(client, root)
        epoch = await allow_dispatch(client)
        accepted_goal = await client.post(
            ROOT + "/objectives",
            json={
                "database_epoch": epoch,
                "text": text,
                "execution_settings": {"permission_level": "workspace_full"},
            },
            headers=key("guide"),
        )
        assert accepted_goal.status_code == 202
        goal = accepted_goal.json()["objective_id"]
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        await asyncio.wait_for(invoked.wait(), 8)
        assert (await change(client, path, "pause", epoch, "pause-active")).status_code == 202
        release.set()
        done = await wait_activity(app, client, path, "execution_finished")
        assert done["execution"]["delivery"]["verification_status"] == "completed"
        assert not (await client.get(f"{ROOT}/objectives/{goal}")).json().get("completion")
        async with app.state.connections.business.engine.connect() as conn:
            before_resume = await conn.scalar(select(func.max(events.c.sequence)))
        count = len(calls)
        resumed = await change(client, path, "resume", epoch, "resume-completed")
        assert resumed.status_code == 202, resumed.text
        async with asyncio.timeout(5):
            while True:
                event = app.state.connections.business.events_committed
                objective = (await client.get(f"{ROOT}/objectives/{goal}")).json()
                if objective["closure"] == "completed":
                    break
                await event.wait()
        assert objective["completion"]["outcome_count"] == 1 and len(calls) == count
        assert (await client.get(path)).json()["run_id"] == done["run_id"]
        async with app.state.connections.business.engine.connect() as conn:
            refreshed = await conn.scalars(
                select(events.c.payload_json).where(
                    events.c.sequence > before_resume,
                    events.c.type == "hyper.task.changed",
                    events.c.payload_json["task_id"].as_string() == item["id"],
                    events.c.payload_json["workspace_id"].as_string() == item["workspace_id"],
                )
            )
            assert [entry["run_status"] for entry in refreshed] == ["succeeded"]


async def change(client, path, name, epoch, request_id, *, scope=None, version=None):
    if version is None:
        version = (await client.get(path)).json()["version"]
    return await client.post(
        path + "/" + name,
        json={"database_epoch": epoch, **(scope or {})},
        headers={**key(request_id), "If-Match": f'"{version}"'},
    )


@pytest.mark.parametrize("action", ["pause", "stop", "detach"])
async def test_control_during_preparation_fences_only_the_selected_work_item(
    tmp_path, monkeypatch, action
):
    roots = [tmp_path / name / "project" for name in ("east", "west")]
    plan = [
        {"outcome": "Review " + root.parent.name, "workspace_reference": str(root)}
        for root in roots
    ]
    waiting, proceed = asyncio.Event(), asyncio.Event()
    selected = []
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        for root in roots:
            await register(client, root, root.parent.name)
        epoch = await allow_dispatch(client, window=1)
        prepare = app.state.session_starts.prepare_first

        async def before_commit(request):
            result = await prepare(request)
            if not selected:
                selected.append(request.workspace_id)
                waiting.set()
                await proceed.wait()
            return result

        monkeypatch.setattr(app.state.session_starts, "prepare_first", before_commit)
        goal = await accepted(client, epoch, f'Check "{roots[0]}" and "{roots[1]}".', "two")
        try:
            await asyncio.wait_for(waiting.wait(), 8)
            items = await task_rows(client, goal)
            target = next(i for i in items if i["workspace_id"] == selected[0])
            other = next(i for i in items if i["id"] != target["id"])
            path = f"{ROOT}/tasks/{target['id']}"
            scope = {"objective_id": goal}
            version = target["version"]
            result = await asyncio.wait_for(
                change(client, path, action, epoch, "control", scope=scope, version=version), 2
            )
            assert result.status_code == 202, result.text
            receipt = result.json()
            assert (receipt["task_id"], receipt["objective_id"]) == (target["id"], goal)
            replayed = await change(
                client, path, action, epoch, "control", scope=scope, version=version
            )
            assert replayed.json() == receipt
            stale = await change(client, path, action, epoch, "stale", scope=scope, version=version)
            assert stale.status_code == 412
            assert (
                await change(
                    client, path, action, "old-database", "control", scope=scope, version=version
                )
            ).status_code == 409
        finally:
            proceed.set()
        async with asyncio.timeout(10):
            while True:
                event = app.state.connections.business.events_committed
                sibling = (await client.get(f"{ROOT}/tasks/{other['id']}")).json()
                if sibling["activity"] == "execution_finished":
                    break
                await event.wait()
        held = (await client.get(path)).json()
        assert held["session_id"] is None and held["run_id"] is None
        assert held["state"] == {"pause": "paused", "stop": "stopped", "detach": "detached"}[action]
        if action != "detach":
            resumed = await change(client, path, "resume", epoch, "resume", scope=scope)
            assert resumed.status_code == 202, resumed.text
            async with asyncio.timeout(8):
                while True:
                    event = app.state.connections.business.events_committed
                    current = (await client.get(path)).json()
                    if current["run_id"]:
                        break
                    await event.wait()
            await wait_status(client, current["run_id"], "succeeded")
        else:
            assert (await change(client, path, "resume", epoch, "resume")).status_code == 409


async def test_detached_run_keeps_its_ceiling_and_original_checkpoint_after_restart(tmp_path):
    directory = tmp_path / "project"
    plan = [{"outcome": "Inspect the values", "workspace_reference": str(directory)}]

    async def ask(_):
        return tool_stream([("ask_user", {"prompt": "Which value should I inspect?"})])

    async with dispatch_service(tmp_path, plan, main_reply=ask) as (app, client, *_):
        await register(client, directory)
        (directory / "values.txt").write_text("original-local-value", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{directory}".', "inspect")
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        detail = (await client.get(path)).json()
        run_id, session = detail["run_id"], detail["session_id"]
        run = await wait_status(client, run_id, "waiting_input")
        (question,) = (await client.get(f"/api/v1/runs/{run_id}/questions")).json()["items"]
        session_url = "/api/v1/sessions/" + session
        before = await client.get(session_url)
        updated = await client.patch(
            session_url,
            json={"permission_level": "workspace_full"},
            headers={**key("writable-session"), "If-Match": before.headers["etag"]},
        )
        assert updated.status_code == 200, updated.text
        scope = {"objective_id": goal, "session_id": session, "run_id": run_id}
        other = await ResourceService(app.state.connections.business).create_session(
            SessionCreate(workspace_id=None, execution_mode=before.json()["execution_mode"]),
            "unrelated",
        )
        assert (
            await change(
                client,
                path,
                "detach",
                epoch,
                "wrong",
                scope={**scope, "session_id": other.body["id"]},
            )
        ).status_code == 409
        released = await change(client, path, "detach", epoch, "release", scope=scope)
        assert released.status_code == 202, released.text
        retained = (await client.get(path)).json()
        assert retained["state"] == "detached" and retained["run_id"] == run_id
        assert retained["run_permission"] == "workspace_readonly"
        assert (await client.get(session_url)).json()["permission_level"] == "workspace_full"
        assert (await client.get("/api/v1/runs/" + run_id)).json()["status"] == "waiting_input"

    calls = []

    async def resume(body):
        calls.append(body)
        if len(calls) == 1:
            return tool_stream([("read_file", {"path": "values.txt"})])
        if len(calls) == 2:
            return tool_stream([("write_file", {"path": "values.txt", "content": "forbidden"})])
        return chat_stream()

    async with dispatch_service(tmp_path, plan, main_reply=resume) as (app, client, *_):
        await answer(client, run_id, question, "Inspect the original value")
        settled = await wait_status(client, run_id, "succeeded")
        assert settled["id"] == run_id and settled["generation"] == run["generation"]
        assert settled["execution_limit"]["permission_level"] == "workspace_readonly"
        assert any("original-local-value" in json.dumps(call["messages"]) for call in calls)
        assert all(
            "write_file" not in {t["function"]["name"] for t in call.get("tools", [])}
            for call in calls
        )
        assert (directory / "values.txt").read_text(encoding="utf-8") == "original-local-value"
        assert (await client.get(path)).json()["state"] == "detached"
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
        async with app.state.connections.business.engine.connect() as conn:
            assert list(
                await conn.scalars(select(runs.c.id).where(runs.c.session_id == session))
            ) == [run_id]
        retried = await client.post(
            f"/api/v1/turns/{settled['turn_id']}/runs",
            json={"retry_of_run_id": run_id},
            headers=key("workspace-retry"),
        )
        assert retried.status_code == 202, retried.text
        personal = await wait_status(client, retried.json()["run_id"], "succeeded")
        assert personal["execution_limit"]["permission_level"] == "workspace_readonly"
        assert (await client.get(path)).json()["run_id"] == run_id
