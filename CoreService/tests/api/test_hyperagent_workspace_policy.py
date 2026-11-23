"""Workspace intake is an inherited, durable boundary on new coordinator assignments."""

import asyncio

import pytest

from tests.api.test_hyperagent_activation import switch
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
from tests.api.test_hyperagent_restore_review import restore
from zeekagent.config import AppSettings
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


def policy_url(workspace):
    return f"/api/v1/workspaces/{workspace}/hyperagent-policy"


async def change(http, workspace, observed, intake, token):
    return await http.patch(
        policy_url(workspace),
        json={"intake": intake, "database_epoch": observed.json()["database_epoch"]},
        headers={**key(token), "If-Match": observed.headers["etag"]},
    )


async def test_workspace_policy_is_scoped_versioned_idempotent_and_epoch_fenced(tmp_path):
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        a = (await register(http, tmp_path / "a" / "project"))["id"]
        b = (await register(http, tmp_path / "b" / "project"))["id"]
        initial = await http.get(policy_url(a))
        assert initial.status_code == 200, initial.text
        assert initial.json()["intake"] == "inherit" and initial.headers["etag"] == '"1"'
        paused = await change(http, a, initial, "paused", "pause-a")
        assert paused.status_code == 200 and paused.json()["workspace_id"] == a
        assert paused.json()["intake"] == "paused" and paused.headers["etag"] == '"2"'
        assert (await change(http, a, initial, "paused", "pause-a")).json() == paused.json()
        assert (await change(http, a, initial, "inherit", "pause-a")).status_code == 409
        assert (await change(http, a, initial, "inherit", "stale")).status_code == 412
        wrong_epoch = await http.patch(
            policy_url(a),
            json={"intake": "inherit", "database_epoch": "old"},
            headers={**key("old"), "If-Match": paused.headers["etag"]},
        )
        assert wrong_epoch.status_code == 409
        other = await http.get(policy_url(b))
        assert other.json()["intake"] == "inherit" and other.headers["etag"] == '"1"'
        assert (await http.get(policy_url("missing"))).status_code == 404
        assert not (await http.get(ROOT)).json()["dispatch_enabled"]


async def test_paused_workspace_waits_across_restart_while_another_workspace_can_finish(tmp_path):
    a, b = tmp_path / "a" / "files", tmp_path / "b" / "files"
    plan = [{"outcome": p.parent.name, "workspace_reference": str(p)} for p in (a, b)]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        app,
        http,
        release,
        invoked,
        _,
    ):
        first_workspace = (await register(http, a))["id"]
        second_workspace = (await register(http, b))["id"]
        initial = await http.get(policy_url(first_workspace))
        assert initial.status_code == 200, initial.text
        assert (await change(http, first_workspace, initial, "paused", "hold")).status_code == 200
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, f'Review "{a}" and "{b}".', "two-workspaces")
        await asyncio.wait_for(invoked.wait(), 8)
        pending = await wait_task(app, http, goal, "workspace_dispatch_paused")
        other = await wait_task(app, http, goal, "dispatched")
        pending = (await http.get(ROOT + "/tasks/" + pending["id"])).json()
        other = (await http.get(ROOT + "/tasks/" + other["id"])).json()
        assert (
            pending["workspace_id"] == first_workspace
            and pending["activity"] == "workspace_dispatch_paused"
        )
        assert (
            not pending.get("session_id")
            and not pending.get("run_id")
            and not pending.get("execution")
        )
        assert other["workspace_id"] == second_workspace and other["run_id"]
        filtered = await http.get(
            ROOT + "/tasks", params={"objective_id": goal, "activity": pending["activity"]}
        )
        assert [r["id"] for r in filtered.json()["items"]] == [pending["id"]]
        current = await http.get(policy_url(second_workspace))
        assert (
            await change(http, second_workspace, current, "paused", "hold-running")
        ).status_code == 200
        release.set()
        await wait_status(
            http, other["run_id"], "succeeded", database=app.state.connections.business
        )
        assert (await http.get(ROOT + "/tasks/" + other["id"])).json()[
            "activity"
        ] == "execution_finished"

    async with dispatch_service(tmp_path, plan) as (app, http, *_):
        saved = await http.get(policy_url(first_workspace))
        assert saved.json()["intake"] == "paused"
        assert (await wait_task(app, http, goal, "workspace_dispatch_paused"))["id"] == pending[
            "id"
        ]
        assert (
            await change(http, first_workspace, saved, "inherit", "allow-again")
        ).status_code == 200
        async with asyncio.timeout(8):
            while True:
                event = app.state.connections.business.events_committed
                resumed = (await http.get(ROOT + "/tasks/" + pending["id"])).json()
                if resumed.get("run_id"):
                    break
                await event.wait()
        await wait_status(
            http, resumed["run_id"], "succeeded", database=app.state.connections.business
        )
        assert {r["id"] for r in await task_rows(http, goal)} == {pending["id"], other["id"]}


@pytest.mark.parametrize("boundary", ["workspace", "user"])
async def test_pause_and_reopen_during_preparation_invalidates_the_old_reservation(
    tmp_path, monkeypatch, boundary
):
    project = tmp_path / "ledger"
    prepared, release, prepared_again, finish = (asyncio.Event() for _ in range(4))
    async with dispatch_service(
        tmp_path, [{"outcome": "Review", "workspace_reference": str(project)}]
    ) as (
        app,
        http,
        *_,
    ):
        workspace = (await register(http, project))["id"]
        initial = await http.get(policy_url(workspace))
        assert initial.status_code == 200, initial.text
        epoch = await allow_dispatch(http)
        prepare = app.state.session_starts.prepare_first

        async def hold(request):
            value = await prepare(request)
            seen, unblock = (prepared_again, finish) if prepared.is_set() else (prepared, release)
            seen.set()
            await unblock.wait()
            return value

        monkeypatch.setattr(app.state.session_starts, "prepare_first", hold)
        goal = await accepted(http, epoch, f'Review "{project}".', "race")
        try:
            await asyncio.wait_for(prepared.wait(), 8)
            if boundary == "workspace":
                paused = await change(http, workspace, initial, "paused", "stop-preparing")
                assert paused.status_code == 200
                assert (await wait_task(app, http, goal, "workspace_dispatch_paused"))[
                    "activity"
                ] == "workspace_dispatch_paused"
                reopened = await change(http, workspace, paused, "inherit", "reopen")
            else:
                paused = await switch(http, await http.get(ROOT), False, "stop-preparing")
                assert paused.status_code == 200
                reopened = await switch(http, paused, True, "reopen")
            assert reopened.status_code == 200
            release.set()
            await asyncio.wait_for(prepared_again.wait(), 8)
            assert not (await http.get("/api/v1/sessions")).json()["items"]
        finally:
            release.set()
            finish.set()
        item = await wait_task(app, http, goal, "dispatched")
        bound = (await http.get(ROOT + "/tasks/" + item["id"])).json()
        assert bound["run_id"] and len((await http.get("/api/v1/sessions")).json()["items"]) == 1


@pytest.mark.parametrize("previous_override", [False, True])
async def test_older_backup_without_goals_preserves_a_later_workspace_pause(
    tmp_path, previous_override
):
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        workspace = (await register(http, tmp_path / "ledger"))["id"]
        saved = await http.get(policy_url(workspace))
        assert saved.status_code == 200, saved.text
        if previous_override:
            paused = await change(http, workspace, saved, "paused", "initial-pause")
            saved = await change(http, workspace, paused, "inherit", "initial-reset")
            assert saved.status_code == 200 and saved.json()["version"] == 3
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        assert (await change(http, workspace, saved, "paused", "after-backup")).status_code == 200
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, []) as (_, http, *_):
        current = await http.get(policy_url(workspace))
        assert current.json()["database_epoch"] != saved.json()["database_epoch"]
        assert current.json()["intake"] == "paused"
        assert current.json()["version"] == saved.json()["version"] + 1
        assert (await change(http, workspace, saved, "inherit", "from-backup")).status_code == 409
