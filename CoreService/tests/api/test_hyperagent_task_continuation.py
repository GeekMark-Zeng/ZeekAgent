"""Continue stopped managed work at its original checkpoint, under the latest user decision."""

import asyncio

import pytest

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_task_controls import change, wait_activity
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.parametrize("decision", ["continue", "newer-stop", "changed-file", "restart"])
async def test_stopped_task_continues_only_its_current_checkpoint(tmp_path, monkeypatch, decision):
    project = tmp_path / "project"
    text = f'Write the ledger in "{project}".'
    plan = [{"outcome": "Write the ledger", "workspace_reference": str(project)}]
    doing, end_response = asyncio.Event(), asyncio.Event()
    requests = 0

    async def respond(_):
        nonlocal requests
        requests += 1
        if requests == 1:
            return tool_stream([("write_file", {"path": "ledger.txt", "content": "saved work"})])
        if requests == 2:
            doing.set()
            await end_response.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        plan,
        source_assignments=[
            dict(input_revision=1, quote=text, owner_index=0, participant_indices=[0])
        ],
        main_reply=respond,
    ) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        created = await client.post(
            ROOT + "/objectives",
            json={
                "database_epoch": epoch,
                "text": text,
                "execution_settings": {"permission_level": "workspace_full"},
            },
            headers=key("ledger"),
        )
        goal = created.json()["objective_id"]
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        native = (await client.get(path)).json()["run_id"]
        try:
            await asyncio.wait_for(doing.wait(), 8)
            assert (await change(client, path, "stop", epoch, "stop")).status_code == 202
            await wait_status(client, native, "cancelled")
        finally:
            end_response.set()
        previous = (await client.get("/api/v1/runs/" + native)).json()
        assert previous["checkpoint_sync"] == "confirmed"
        before = await effect_rows(app.state.runs, native)
        assert len(before) == 1 and before[0]["status"] == "succeeded"
        reading, proceed = asyncio.Event(), asyncio.Event()
        saved = app.state.connections.saver.aget_tuple

        async def slow_checkpoint(config):
            if (
                config["configurable"].get("checkpoint_id")
                == previous["checkpoint_ref"]["checkpoint_id"]
            ):
                reading.set()
                await proceed.wait()
            return await saved(config)

        monkeypatch.setattr(app.state.connections.saver, "aget_tuple", slow_checkpoint)
        try:
            receipt = await asyncio.wait_for(change(client, path, "resume", epoch, "continue"), 2)
            assert receipt.status_code == 202, receipt.text
            await asyncio.wait_for(reading.wait(), 5)
            assert (await client.get(path)).json()["activity"] == "verifying_checkpoint"
            if decision == "newer-stop":
                latest = await asyncio.wait_for(
                    change(client, path, "stop", epoch, "stop-again"), 2
                )
                assert latest.status_code == 202, latest.text
            elif decision == "changed-file":
                (project / "ledger.txt").write_text("later user work", encoding="utf-8")
        finally:
            if decision != "restart":
                proceed.set()
        if decision == "newer-stop":
            await asyncio.wait_for(asyncio.shield(app.state.dispatcher.managed.checking), 5)
            await wait_activity(app, client, path, "stopped")
            assert (await client.get("/api/v1/runs/" + native)).json()["status"] == "cancelled"
            assert requests == 2
        elif decision == "changed-file":
            held = await wait_activity(app, client, path, "review_required")
            assert held["dispatch_reason"] == "continuation_files_changed"
            assert (project / "ledger.txt").read_text(encoding="utf-8") == "later user work"
            assert (await client.get("/api/v1/runs/" + native)).json()["status"] == "cancelled"
            (project / "ledger.txt").write_text("saved work", encoding="utf-8")
            retried = await change(client, path, "resume", epoch, "review-again")
            assert retried.status_code == 202, retried.text
            assert (await wait_activity(app, client, path, "execution_finished"))[
                "run_id"
            ] == native
        elif decision == "restart":
            assert (await client.get("/api/v1/runs/" + native)).json()["status"] == "cancelled"
        else:
            await wait_activity(app, client, path, "execution_finished")
            current = (await client.get("/api/v1/runs/" + native)).json()
            assert (current["generation"], current["thread_id"]) == (
                previous["generation"],
                previous["thread_id"],
            )
        assert (await client.get(path)).json()["run_id"] == native
        assert await effect_rows(app.state.runs, native) == before

    if decision == "restart":
        async with dispatch_service(tmp_path, plan, main_reply=respond) as (app, client, *_):
            restored = await wait_activity(app, client, path, "execution_finished")
            current = (await client.get("/api/v1/runs/" + native)).json()
            assert (restored["run_id"], current["generation"], current["thread_id"]) == (
                native,
                previous["generation"],
                previous["thread_id"],
            )
            assert await effect_rows(app.state.runs, native) == before
