"""A user's global switch suspends coordinator commands without stopping native workspace runs."""

import asyncio
import json
import os
import sqlite3
import sys
from contextlib import closing

import httpx2
import pytest

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import accepted, document, planner, wait_plan, write
from tests.api.test_hyperagent_restore_review import restore
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


async def switch(http, state, enabled, token):
    return await http.patch(
        ROOT,
        json={"database_epoch": state.json()["database_epoch"], "enabled": enabled},
        headers={**key(token), "If-Match": state.headers["etag"]},
    )


async def test_new_installation_requires_user_activation_before_its_first_objective(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    write(tmp_path, document())
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        initial = await http.get(ROOT)
        assert initial.status_code == 200
        assert (initial.json()["enabled"], initial.json()["dispatch_enabled"]) == (False, False)
        epoch = initial.json()["database_epoch"]
        response = await http.post(
            ROOT + "/objectives",
            json={"database_epoch": epoch, "text": "Inspect the Harbor delivery."},
            headers=key("while-disabled"),
        )
        assert response.status_code == 409, response.text
        assert response.json()["error"]["details"]["reason"] == "coordination_disabled"
        assert (await http.get(ROOT + "/objectives")).json()["items"] == []
        enabled = await switch(http, initial, True, "first-opt-in")
        assert enabled.status_code == 200 and enabled.json()["dispatch_enabled"] is False
        identity = await accepted(http, epoch, "Inspect the Harbor delivery.", "after-opt-in")
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        saved = await http.get(ROOT)
        assert saved.json()["enabled"] is True and saved.headers["etag"] == enabled.headers["etag"]
        assert (await http.get(f"{ROOT}/objectives/{identity}")).status_code == 200


@pytest.mark.skipif(
    sys.platform != "win32" or not os.environ.get("ZEEK_HYPER_COMPARE_STUDIO"),
    reason="Requires an explicitly selected packaged Studio",
)
async def test_packaged_first_installation_retains_the_users_opt_in_after_studio_restarts(tmp_path):
    from tests.runtime.hyperagent_packaged_inventory import running_studio

    image = os.environ["ZEEK_HYPER_COMPARE_STUDIO"]
    async with running_studio(tmp_path, image) as (client, original_build):
        initial = await client.get(ROOT)
        epoch = initial.json()["database_epoch"]
        assert not initial.json()["enabled"] and not initial.json()["dispatch_enabled"]
        rejected = await client.post(
            ROOT + "/objectives",
            headers=key("cold-start"),
            json={"database_epoch": epoch, "text": "Review Harbor."},
        )
        assert rejected.status_code == 409
        assert rejected.json()["error"]["details"]["reason"] == "coordination_disabled"
        enabled = await switch(client, initial, True, "user-opt-in")
        assert enabled.status_code == 200 and enabled.json()["enabled"]
    async with running_studio(tmp_path, image) as (client, reopened_build):
        assert reopened_build == original_build
        restored = await client.get(ROOT)
        assert restored.json()["database_epoch"] == epoch
        assert restored.headers["etag"] == enabled.headers["etag"]
        assert restored.json()["enabled"] and not restored.json()["dispatch_enabled"]
        assert (await client.get(ROOT + "/objectives")).json()["items"] == []


@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_direct_sessions_can_start_before_the_first_coordinator_opt_in(tmp_path, strategy):
    async with dispatch_service(tmp_path, [], activate_on_first_start=False) as (_, http, *_):
        workspace = await register(http, tmp_path / "project")
        started = await http.post(
            "/api/v1/sessions",
            headers=key("direct-session"),
            json={
                "workspace_id": workspace["id"],
                "execution_mode": "trusted_local",
                "verification_strategy": strategy,
                "permission_level": "workspace_readonly",
                "input": {"content_blocks": [{"type": "text", "text": "Review the checklist."}]},
            },
        )
        assert started.status_code == 201, started.text
        native = started.json()
        assert native["run"]["run_id"]
        assert native["session"]["permission_level"] == "workspace_readonly"
        developments = await http.get(f"/api/v1/sessions/{native['session']['id']}/developments")
        (development,) = developments.json()["items"]
        assert development["verification_policy"]["strategy"] == strategy
        assert not (await http.get(ROOT)).json()["enabled"]
        assert (await http.get(ROOT + "/objectives")).json()["items"] == []


@pytest.mark.parametrize("previous", [None, {"dispatch_enabled": True, "max_active_work_items": 3}])
async def test_existing_database_without_an_activation_field_keeps_its_legacy_choice(
    tmp_path, previous
):
    settings = AppSettings(data_dir=tmp_path)
    write(tmp_path, document())
    original = create_app(settings, start_executor=False)
    async with original.router.lifespan_context(original):
        pass
    # Earlier coordinator versions used an implicit enabled policy when no record existed.
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
        db.execute("DELETE FROM zeek_service_meta WHERE key='hyperagent.coordinator_model'")
        if previous:
            db.execute(
                "INSERT INTO zeek_service_meta(key, value_json, version) VALUES(?, ?, ?)",
                ("hyperagent.coordinator_model", json.dumps(previous), 3),
            )
    reopened = create_app(settings, start_executor=False)
    async with reopened.router.lifespan_context(reopened), open_local(reopened) as http:
        legacy = await http.get(ROOT)
        assert legacy.json()["enabled"] and legacy.json()["dispatch_enabled"] is bool(previous)
        assert legacy.json()["max_active_work_items"] == (3 if previous else 5)
        disabled = await switch(http, legacy, False, "record-choice")
        assert disabled.status_code == 200 and not disabled.json()["enabled"]
        assert disabled.json()["dispatch_enabled"] == legacy.json()["dispatch_enabled"]


async def test_switch_releases_inflight_planning_and_preserves_accepted_receipts_across_restart(
    tmp_path,
):
    async with planner(tmp_path) as (_, http, calls, entered, release):
        state = await http.get(ROOT)
        epoch = state.json()["database_epoch"]
        identity = await accepted(http, epoch, "Continue this plan later.", "first")
        await asyncio.wait_for(entered.wait(), 8)
        path = f"{ROOT}/objectives/{identity}"
        job = (await http.get(path)).json()["planning"]["job_id"]
        paused = await switch(http, state, False, "off")
        assert paused.status_code == 200, paused.text
        assert not paused.json()["enabled"] and not paused.json()["dispatch_enabled"]
        assert (await switch(http, state, False, "off")).json() == paused.json()
        assert (await switch(http, state, True, "stale")).status_code == 412
        assert await accepted(http, epoch, "Continue this plan later.", "first") == identity
        denied = await http.post(
            ROOT + "/objectives",
            json={"database_epoch": epoch, "text": "Fresh request"},
            headers=key("fresh"),
        )
        assert denied.status_code == 409 and "coordination_disabled" in denied.text
        assert (await http.get("/api/v1/jobs/" + job)).json()["status"] == "queued"
        release.set()
        assert len(calls) == 1 and (await http.get(path)).json()["planning"]["plan"] is None
    async with planner(tmp_path) as (_, http, calls, entered, release):
        state = await http.get(ROOT)
        assert state.json()["enabled"] is False and not calls
        assert (await http.get("/api/v1/jobs/" + job)).json()["status"] == "queued"
        assert (await switch(http, state, True, "back")).status_code == 200
        await asyncio.wait_for(entered.wait(), 8)
        release.set()
        detail = await wait_plan(http, identity, "proposed")
        assert detail["planning"]["job_id"] == job and detail["work_item_count"] == 0
        assert len(calls) == 1


async def test_global_pause_leaves_native_execution_intact_and_honors_later_stop(tmp_path):
    project = tmp_path / "ledger"
    proposals = [{"outcome": "Review", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, proposals, hold_execution=True) as (
        app,
        http,
        release,
        invoked,
        _,
    ):
        await register(http, project)
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, f'Review "{project}".', "initial")
        await asyncio.wait_for(invoked.wait(), 8)
        task = await wait_task(app, http, goal, "dispatched")
        path = ROOT + "/tasks/" + task["id"]
        run = (await http.get(path)).json()["run_id"]
        paused = await switch(http, await http.get(ROOT), False, "pause")
        assert paused.status_code == 200, paused.text
        assert paused.json()["dispatch_enabled"] is True
        release.set()
        await wait_status(http, run, "succeeded", database=app.state.connections.business)
        owner = f"{ROOT}/objectives/{goal}"
        current = await http.get(owner)
        stop = await http.post(
            owner + "/stop",
            json={"database_epoch": epoch},
            headers={**key("stop"), "If-Match": current.headers["etag"]},
        )
        assert stop.status_code == 202, stop.text
        assert (await switch(http, paused, True, "back")).status_code == 200
        assert (await http.get(owner)).json()["intent"] == "stopped"
        assert (await http.get(path)).json()["run_id"] == run


async def test_restoring_backup_without_a_setting_keeps_a_later_global_shutdown(tmp_path):
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        state = await http.get(ROOT)
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        paused = await switch(http, state, False, "later-off")
        assert paused.status_code == 200, paused.text
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        restored = await http.get(ROOT)
        assert restored.json()["database_epoch"] != state.json()["database_epoch"]
        assert restored.json()["enabled"] is False
        assert (await switch(http, state, True, "obsolete-epoch")).status_code == 409


async def test_delayed_provider_reply_cannot_publish_after_switch_is_reopened(tmp_path):
    write(tmp_path, document())
    entered, revoked, release = (asyncio.Event() for _ in range(3))
    calls = []

    async def provider(_):
        attempt = len(calls) + 1
        calls.append(attempt)
        if attempt == 1:
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                revoked.set()
                await release.wait()
        plan = {
            "summary": f"Attempt {attempt}",
            "proposals": [{"outcome": "Check the delivery", "workspace_reference": None}],
            "dependencies": [],
        }
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=json_stream(plan).encode()
        )

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(provider))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        state = await http.get(ROOT)
        goal = await accepted(
            http, state.json()["database_epoch"], "Check the delivery.", "initial"
        )
        try:
            await asyncio.wait_for(entered.wait(), 8)
            paused = await switch(http, state, False, "off")
            assert paused.status_code == 200
            await asyncio.wait_for(revoked.wait(), 8)
            assert (await switch(http, paused, True, "back")).status_code == 200
        finally:
            release.set()
        detail = await wait_plan(http, goal, "proposed")
        assert detail["planning"]["plan"]["summary"] == "Attempt 2"
        assert calls == [1, 2]


async def test_stop_while_disabled_prevents_the_suspended_plan_from_contacting_its_model_again(
    tmp_path,
):
    async with planner(tmp_path) as (_, http, calls, entered, release):
        state = await http.get(ROOT)
        epoch = state.json()["database_epoch"]
        original = await accepted(http, epoch, "Keep this report private.", "first")
        await asyncio.wait_for(entered.wait(), 8)
        paused = await switch(http, state, False, "off")
        assert paused.status_code == 200
        owner = f"{ROOT}/objectives/{original}"
        detail = await http.get(owner)
        stopped = await http.post(
            owner + "/stop",
            json={"database_epoch": epoch},
            headers={**key("stop-while-off"), "If-Match": detail.headers["etag"]},
        )
        assert stopped.status_code == 202
        release.set()
        assert (await switch(http, paused, True, "back")).status_code == 200
        next_goal = await accepted(http, epoch, "Inspect the separate delivery.", "next")
        await wait_plan(http, next_goal, "proposed")
        stopped = (await http.get(owner)).json()
        assert stopped["intent"] == "stopped" and not stopped["planning"]["plan"]
        assert len(calls) == 2 and "Keep this report private." not in json.dumps(calls[-1][1])


async def test_automatic_report_received_while_off_is_reviewed_once_after_reenable(tmp_path):
    project = tmp_path / "ledger"
    reports = []
    message = "Confirm version seven."

    async def respond(body):
        prompt = json.dumps(body["messages"])
        if "Analyze the workspace reports" in prompt:
            reports.append(prompt)
            return json_stream(
                {"summary": "Review the version.", "next_steps": [], "source_numbers": [1]}
            )
        if message not in prompt and "report_id" not in prompt:
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": message})]
            )
        return chat_stream()

    plan = [{"outcome": "Review the ledger", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan, main_reply=respond, hold_execution=True) as (
        app,
        http,
        release,
        invoked,
        _,
    ):
        await register(http, project)
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, f'Review "{project}".', "initial")
        await asyncio.wait_for(invoked.wait(), 8)
        item = await wait_task(app, http, goal, "dispatched")
        path = ROOT + "/tasks/" + item["id"]
        run = (await http.get(path)).json()["run_id"]
        paused = await switch(http, await http.get(ROOT), False, "pause")
        assert paused.status_code == 200
        release.set()
        await wait_status(http, run, "succeeded", database=app.state.connections.business)
        (report,) = (await http.get(path + "/reports")).json()["items"]
        review = f"{ROOT}/objectives/{goal}/reviews/{report['review_id']}"
        receipt = (await http.get(review)).json()
        assert receipt["status"] == "queued" and not reports
        assert (await switch(http, paused, True, "back")).status_code == 200
        async with asyncio.timeout(8):
            while True:
                event = app.state.connections.business.events_committed
                receipt = (await http.get(review)).json()
                if receipt["analysis"]:
                    break
                await event.wait()
        assert len(reports) == 1 and message in reports[0]
        assert receipt["sources"][0]["id"] == report["id"]
