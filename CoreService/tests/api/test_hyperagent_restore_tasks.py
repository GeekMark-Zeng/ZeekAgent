"""A user can continue a verified remainder without replaying an already performed peer."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from tests.api.test_hyperagent_dependencies import link, tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    restrict_original_dispatch,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_restore_review import decision, queued_backup, restore
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.run_tables import runs
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import work_items


async def bound(client, task):
    async with asyncio.timeout(10):
        while True:
            value = (await client.get(f"{ROOT}/tasks/{task}")).json()
            if value.get("run_id"):
                return value
            await asyncio.sleep(0.04)


@pytest.fixture
async def mixed_backup(tmp_path, monkeypatch):
    names = ["Posted", "Dependent", "Audit", "Archive"]
    paths = [tmp_path / name / "project" for name in names]
    proposals = [
        {"workspace_reference": str(p), "outcome": "Inspect " + p.parent.name} for p in paths
    ]
    original = (
        "\n".join(f'For "{p}": inspect {p.parent.name}.' for p in paths) + "\nPRIVATE_ORIGINAL_81."
    )
    async with dispatch_service(tmp_path, proposals, dependencies=[link(0, 1)]) as (
        app,
        client,
        *_,
    ):
        monkeypatch.setattr(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        )
        for p in paths:
            await register(client, p, p.parent.name)
        epoch = await allow_dispatch(client)
        res = await client.post(
            ROOT + "/objectives",
            headers=key("old"),
            json={
                "database_epoch": epoch,
                "text": original,
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        goal = res.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        ids = {row["workspace_name"]: row["id"] for row in (await tasks(client, goal))["items"]}
        assert ids.keys() == set(names)
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    calls = 0

    async def post(body):
        nonlocal calls
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "receipt.txt", "content": "posted once"})])
        if calls == 2:
            return tool_stream([("read_file", {"path": "receipt.txt"})])
        if calls == 3:
            return tool_stream([("submit_verification", submission(paths=["receipt.txt"]))])
        return chat_stream()

    # Let one worker finish before replacing the database. The restored scheduler is unmodified.
    with monkeypatch.context() as original_worker:
        restrict_original_dispatch(original_worker, work_items.c.id == ids["Posted"])
        async with dispatch_service(tmp_path, [], main_reply=post) as (app, client, *_):
            run = await bound(client, ids["Posted"])
            await wait_status(
                client, run["run_id"], "succeeded", database=app.state.connections.business
            )
    assert (paths[0] / "receipt.txt").read_text() == "posted once"
    await restore(maintenance, backup)
    return maintenance, f"{ROOT}/objectives/{goal}", ids


def scoped(review, task, command, permission=None):
    body = decision(review, command)
    body["restore_review"]["task_id"] = task
    if permission is not None:
        body["restore_review"]["permission_level"] = permission
    return body


async def test_independent_restored_tasks_keep_separate_instructions_grants_and_receipts(
    tmp_path, mixed_backup
):
    _, path, ids = mixed_backup
    reads = {}
    commands = {
        "Audit": "Read entry.txt. REVIEW_ONLY_A.",
        "Archive": "Inspect entry.txt. REVIEW_ONLY_B.",
    }

    async def inspect(body):
        messages = str(body["messages"])
        name = "Audit" if "REVIEW_ONLY_A" in messages else "Archive"
        assert ("REVIEW_ONLY_A" in messages) != ("REVIEW_ONLY_B" in messages)
        reads[name] = reads.get(name, 0) + 1
        if reads[name] == 1:
            return tool_stream([("read_file", {"path": "entry.txt"})])
        if reads[name] == 2:
            assert "submit_verification" in {tool["function"]["name"] for tool in body["tools"]}
            proof = submission(paths=["entry.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=commands[name], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    for name in ("Audit", "Archive"):
        (tmp_path / name / "project" / "entry.txt").write_text(name + " ledger", encoding="utf-8")
    async with dispatch_service(tmp_path, [], main_reply=inspect, verification_requested=True) as (
        app,
        client,
        _,
        _,
        calls,
    ):
        review = (await client.get(path + "/restore-review")).json()
        rows = {r["task_id"]: r for r in review["items"]}
        assert rows[ids["Audit"]].get("permission_ceiling") == "workspace_full"
        assert rows[ids["Archive"]].get("permission_ceiling") == "workspace_full"
        assert not rows[ids["Posted"]].get("permission_ceiling")
        assert rows[ids["Dependent"]]["reason"] == "dependency_review_required"
        assert not rows[ids["Dependent"]].get("permission_ceiling")
        task_path = f"{ROOT}/tasks/{ids['Audit']}"
        restored = await client.get(task_path)
        priority = await client.patch(
            task_path + "/priority",
            headers={**key("held-priority"), "If-Match": restored.headers["etag"]},
            json={
                "database_epoch": review["database_epoch"],
                "objective_id": restored.json()["objective_id"],
                "priority": "urgent",
            },
        )
        assert priority.status_code == 409
        assert (await client.get(task_path)).json() == restored.json()
        held = await client.post(
            path + "/inputs",
            json={
                "database_epoch": review["database_epoch"],
                "text": "PRIVATE_HELD_93 remains in the coordination history.",
            },
            headers=key("held-note"),
        )
        assert held.status_code == 202, held.text
        prior = await client.get(path)
        headers = {**key("select-a"), "If-Match": prior.headers["etag"]}
        for name in ("Posted", "Dependent"):
            blocked = await client.post(
                path + "/resume",
                headers={**headers, **key(name)},
                json=scoped(review, ids[name], "Do it again."),
            )
            assert blocked.status_code == 409
        upgraded = await client.post(
            path + "/resume",
            headers={**headers, **key("higher")},
            json=scoped(review, ids["Audit"], "Inspect this task.", "full"),
        )
        assert upgraded.status_code == 403
        first = scoped(review, ids["Audit"], commands["Audit"])
        accepted = await client.post(path + "/resume", headers=headers, json=first)
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["review_required"] and accepted.json()["closure"] == "open"
        assert accepted.json()["unassigned_required"] == prior.json()["unassigned_required"]
        a = await bound(client, ids["Audit"])
        second = scoped(review, ids["Archive"], commands["Archive"], "workspace_full")
        next_headers = {**key("select-b"), "If-Match": (await client.get(path)).headers["etag"]}
        params = {"plan_view": "summary"}
        accepted_b = await client.post(
            path + "/resume", headers=next_headers, json=second, params=params
        )
        assert accepted_b.status_code == 202, accepted_b.text
        replay_b = await client.post(
            path + "/resume", headers=next_headers, json=second, params=params
        )
        assert replay_b.json() == accepted_b.json()
        assert (
            await client.post(path + "/resume", headers=next_headers, json=second)
        ).status_code == 409
        b = await bound(client, ids["Archive"])
        for item, level in ((a, "workspace_readonly"), (b, "workspace_full")):
            await wait_status(client, item["run_id"], "succeeded")
            run = (await client.get("/api/v1/runs/" + item["run_id"])).json()
            assert run["execution_limit"]["permission_level"] == level
        assert reads.keys() == {"Audit", "Archive"}
        assert not any(
            "Propose the outcomes" in call
            or "PRIVATE_ORIGINAL_81" in call
            or "PRIVATE_HELD_93" in call
            for call in calls
        )
        assert (await client.get(f"{ROOT}/tasks/{ids['Posted']}")).json()[
            "state"
        ] == "review_required"
        assert (await client.get(f"{ROOT}/tasks/{ids['Dependent']}")).json()[
            "state"
        ] == "review_required"
        assert not (await client.get(path)).json().get("completion")
        checklist = (await client.get(path + "/requirements")).json()["items"]
        for name, command in commands.items():
            (verified,) = [s for s in checklist if s["text"] == command]
            assert verified["state"] == "local_verified" and verified["owner_task_id"] == ids[name]
        assert all(
            s["state"] == "review_required" for s in checklist if s["text"] not in commands.values()
        )
        async with asyncio.timeout(6):
            while True:
                notices = (
                    await client.get(
                        ROOT + "/notifications",
                        params={"objective_id": path.rsplit("/", 1)[1], "unread_only": True},
                    )
                ).json()
                observed_tasks = set()
                for notice in notices["items"]:
                    if notice["purpose"] == "stage":
                        members = (
                            await client.get(f"{ROOT}/notifications/{notice['id']}/sources")
                        ).json()["items"]
                        observed_tasks.update(
                            m["source"]["task_id"] for m in members if m.get("source")
                        )
                if observed_tasks == {ids["Audit"], ids["Archive"]}:
                    break
                await asyncio.sleep(0.1)
        state = (await client.get(path + "/restore-review")).json()
        assert sorted(
            r["task_id"] for r in state["items"] if r.get("continued_input_id")
        ) == sorted([ids["Audit"], ids["Archive"]])
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 2
        assert (tmp_path / "Posted" / "project" / "receipt.txt").read_text() == "posted once"
    async with dispatch_service(tmp_path, []) as (_, client, _, _, calls):
        replay = await client.post(path + "/resume", json=first, headers=headers)
        assert replay.status_code == 202 and replay.json() == accepted.json() and not calls


async def test_scope_is_lost_if_the_goal_stops_or_the_directory_is_replaced(tmp_path, mixed_backup):
    maintenance, path, ids = mixed_backup
    app = create_app(maintenance.settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        review = (await client.get(path + "/restore-review")).json()
        version = (await client.get(path)).headers["etag"]
        original = tmp_path / "Audit" / "project"
        original.rename(tmp_path / "former-audit")
        original.mkdir()
        action = scoped(review, ids["Audit"], "Read the audit ledger.")
        blocked = await client.post(
            path + "/resume", headers={**key("new-root"), "If-Match": version}, json=action
        )
        assert (
            blocked.status_code == 409
            and blocked.json()["error"]["details"]["reason"] == "workspace_changed"
        )
        stopped = await client.post(
            path + "/stop",
            headers={**key("stop"), "If-Match": version},
            json={"database_epoch": review["database_epoch"]},
        )
        assert stopped.status_code == 202
        after = await client.post(
            path + "/resume",
            headers={**key("late"), "If-Match": stopped.headers["etag"]},
            json=scoped(review, ids["Archive"], "Read this ledger."),
        )
        assert after.status_code == 409
        final = (await client.get(path + "/restore-review")).json()
        assert final["eligibility"] == "stopped" and all(
            not r.get("permission_ceiling") for r in final["items"]
        )
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 0


async def test_whole_readmission_closes_from_the_fresh_scope_alone(tmp_path, monkeypatch):
    project = tmp_path / "project"
    maintenance, backup, goal, _, _ = await queued_backup(
        tmp_path, project, monkeypatch, strategy="goal"
    )
    await restore(maintenance, backup)
    (project / "entry.txt").write_text("fresh ledger", encoding="utf-8")
    command = f'Inspect the receipt in "{project}".'
    called = 0

    async def verify(body):
        nonlocal called
        called += 1
        if called == 1:
            return tool_stream([("read_file", {"path": "entry.txt"})])
        if called == 2:
            assert "submit_verification" in {tool["function"]["name"] for tool in body["tools"]}
            proof = submission(paths=["entry.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=command, evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    plans = [{"workspace_reference": str(project), "outcome": "Inspect the receipt."}]
    claims = [{"input_revision": 2, "quote": command, "owner_index": 0, "participant_indices": [0]}]
    async with dispatch_service(
        tmp_path, plans, main_reply=verify, source_assignments=claims, verification_requested=True
    ) as (_, client, *_):
        path = ROOT + "/objectives/" + goal
        obj = await client.get(path)
        review = (await client.get(path + "/restore-review")).json()
        resp = await client.post(
            path + "/resume",
            headers={**key("review-whole"), "If-Match": obj.headers["etag"]},
            json=decision(review, command),
        )
        assert resp.status_code == 202, resp.text
        async with asyncio.timeout(10):
            while True:
                placed = (await tasks(client, goal))["items"]
                current = next((x for x in placed if x["input_revision"] == 2), None)
                if current:
                    break
                await asyncio.sleep(0.04)
        reopened = await bound(client, current["id"])
        await wait_status(client, reopened["run_id"], "succeeded")
        fresh = (await client.get(f"{ROOT}/tasks/{reopened['id']}")).json()
        assert fresh["execution"]["verification_strategy"] == "standard"
        (entry,) = (await client.get(path + "/requirements")).json()["items"]
        assert entry["text"] == command and entry["state"] == "local_verified", entry
        final = (await client.get(path)).json()
        assert final["closure"] == "completed" and final["completion"]["outcome_count"] == 1


async def test_paused_partial_goal_restores_only_accepted_queue_entries_after_restart(
    tmp_path, monkeypatch, mixed_backup
):
    _, path, ids = mixed_backup
    async with dispatch_service(tmp_path, []) as (app, client, *_):
        monkeypatch.setattr(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        )
        review = (await client.get(path + "/restore-review")).json()
        details = await client.get(path)
        epoch = {"database_epoch": review["database_epoch"]}
        for name in ("Audit", "Archive"):
            details = await client.post(
                path + "/resume",
                json=scoped(review, ids[name], "Inspect " + name + "."),
                headers={**key(name), "If-Match": details.headers["etag"]},
            )
            assert details.status_code == 202, details.text
        assert details.json().get("has_reviewed_tasks") is True
        paused = await client.post(
            path + "/pause",
            json=epoch,
            headers={**key("pause"), "If-Match": details.headers["etag"]},
        )
        assert paused.status_code == 202 and paused.json()["intent"] == "paused"
    async with dispatch_service(tmp_path, []) as (app, client, *_):
        assert (await client.get(path)).json()["intent"] == "paused"
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 0
        resumed = await client.post(
            path + "/resume",
            json=epoch,
            headers={**key("continue-approved"), "If-Match": paused.headers["etag"]},
        )
        assert resumed.status_code == 202 and resumed.json()["review_required"], resumed.text
        for name in ("Audit", "Archive"):
            task = await bound(client, ids[name])
            await wait_status(client, task["run_id"], "succeeded")
        for name in ("Posted", "Dependent"):
            assert not (await client.get(f"{ROOT}/tasks/{ids[name]}")).json().get("run_id")
