"""Settle native children and approval continuations with the ceiling retained at detach."""

import asyncio
import json
from pathlib import Path

from sqlalchemy import select

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_task_controls import change
from tests.api.test_session_starts import wait_job
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_native_approvals import decide
from zeekagent.modules.storage.api.working_copy_tables import working_copies


async def set_permission(client, session_url, level):
    current = await client.get(session_url)
    response = await client.patch(
        session_url, headers={"If-Match": current.headers["etag"]}, json={"permission_level": level}
    )
    assert response.status_code == 200, response.text


async def test_old_approval_callback_cannot_widen_a_detached_run(tmp_path, monkeypatch):
    project, service = tmp_path / "project", tmp_path / "core"
    service.mkdir()
    target = tmp_path / "private-fixture.txt"
    calls = 0

    async def reply(_):
        nonlocal calls
        calls += 1
        return (
            tool_stream([("write_file", {"path": str(target), "content": "example"})])
            if calls == 1
            else chat_stream()
        )

    async with dispatch_service(
        service,
        [{"workspace_reference": str(project), "outcome": "Prepare the reviewed file"}],
        main_reply=reply,
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        await register(client, project)
        epoch = await allow_dispatch(client)
        result = await client.post(
            ROOT + "/objectives",
            json={
                "database_epoch": epoch,
                "text": f'Prepare the file in "{project}".',
                "execution_settings": {"permission_level": "full"},
            },
            headers=key("prepare"),
        )
        goal = result.json()["objective_id"]
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        detail = (await client.get(path)).json()
        session_url = "/api/v1/sessions/" + detail["session_id"]
        await asyncio.wait_for(invoked.wait(), 8)
        await set_permission(client, session_url, "workspace_full")
        release.set()
        run = await wait_status(client, detail["run_id"], "waiting_approval")
        (approval,) = (await client.get("/api/v1/approvals", params={"run_id": run["id"]})).json()[
            "items"
        ]
        started, resume = asyncio.Event(), asyncio.Event()
        original = app.state.connections.saver.aget_tuple

        async def hold_checkpoint(config):
            if (
                config["configurable"].get("checkpoint_id")
                == run["checkpoint_ref"]["checkpoint_id"]
            ):
                started.set()
                await resume.wait()
            return await original(config)

        monkeypatch.setattr(app.state.connections.saver, "aget_tuple", hold_checkpoint)
        try:
            recorded = await decide(client, approval, "approve")
            assert recorded.status_code == 200
            await asyncio.wait_for(started.wait(), 4)
            await set_permission(client, session_url, "workspace_readonly")
            detached = await asyncio.wait_for(change(client, path, "detach", epoch, "release"), 2)
            assert detached.status_code == 202, detached.text
            await set_permission(client, session_url, "workspace_full")
        finally:
            resume.set()
        job = await wait_job(client, recorded.json()["approval"]["continuation_job_id"])
        assert job["status"] == "failed" and not target.exists()
        assert (await client.get(path)).json()["run_permission"] == "workspace_readonly"
        assert (await client.get(session_url)).json()["permission_level"] == "workspace_full"
        assert calls == 1


async def test_inflight_native_child_uses_the_detached_run_ceiling(tmp_path):
    project, service = tmp_path / "project", tmp_path / "core"
    service.mkdir()
    ready, release = asyncio.Event(), asyncio.Event()
    child_calls, parent_calls = [], []

    async def reply(body):
        if "Do not assume access to the parent conversation" in json.dumps(body["messages"][0]):
            child_calls.append(body)
            if len(child_calls) == 1:
                ready.set()
                await release.wait()
                return tool_stream([("write_file", {"path": "canary.txt", "content": "forbidden"})])
            return chat_stream()
        parent_calls.append(body)
        if len(parent_calls) == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect the ledger",
                            "acceptance_criteria": ["Report the ledger value"],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        return chat_stream()

    async with dispatch_service(
        service,
        [{"workspace_reference": str(project), "outcome": "Investigate ledger entries"}],
        main_reply=reply,
    ) as (app, client, *_):
        await register(client, project)
        (project / "canary.txt").write_text("preserved", encoding="utf-8")
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            json={"database_epoch": epoch, "text": f'Investigate "{project}".'},
            headers=key("child"),
        )
        goal = created.json()["objective_id"]
        try:
            await asyncio.wait_for(ready.wait(), 12)
            item = await wait_task(app, client, goal, "dispatched")
            path = f"{ROOT}/tasks/{item['id']}"
            detail = (await client.get(path)).json()
            await set_permission(
                client, "/api/v1/sessions/" + detail["session_id"], "workspace_full"
            )
            detached = await change(client, path, "detach", epoch, "release")
            assert detached.status_code == 202, detached.text
        finally:
            release.set()
        async with asyncio.timeout(20):
            while True:
                event = app.state.connections.business.events_committed
                tasks = (
                    await client.get(f"/api/v1/developments/{detail['development_id']}/agent-tasks")
                ).json()["items"]
                if tasks and tasks[0]["status"] in {"succeeded", "accepted", "blocked", "failed"}:
                    break
                await event.wait()
        assert len(child_calls) >= 2
        assert all(
            "write_file" not in {t["function"]["name"] for t in call.get("tools", [])}
            for call in child_calls
        )
        async with app.state.connections.business.engine.connect() as conn:
            copy = await conn.scalar(
                select(working_copies.c.snapshot_json["root_path"].as_string()).where(
                    working_copies.c.session_id == detail["session_id"]
                )
            )
        assert (
            (Path(copy) / "canary.txt").read_bytes()
            == (project / "canary.txt").read_bytes()
            == b"preserved"
        )
