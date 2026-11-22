"""A restored coordinator needs current evidence and a fresh user decision to dispatch."""

import asyncio
import hashlib
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key, open_local
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.run_tables import runs

OLD = "ORIGINAL_UNSENT_INSTRUCTION_741"
REMAINING = "Inspect the final receipt."


async def queued_backup(root, project, monkeypatch, *, can_write=False, strategy=None):
    proposals = [{"outcome": "Inspect the receipt.", "workspace_reference": str(project)}]
    async with dispatch_service(root, proposals) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        monkeypatch.setattr(
            app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
        )
        body = {"database_epoch": epoch, "text": f'{OLD} in "{project}".'}
        if can_write:
            body["execution_settings"] = {"permission_level": "workspace_full"}
        if strategy is not None:
            body.setdefault("execution_settings", {})["verification_strategy"] = strategy
        response = await client.post(ROOT + "/objectives", json=body, headers=key("original"))
        assert response.status_code == 202, response.text
        goal = response.json()["objective_id"]
        task = (await wait_task(app, client, goal, "ready"))["id"]
    maintenance = DatabaseMaintenance(AppSettings(data_dir=root))
    return maintenance, await asyncio.to_thread(maintenance.backup), goal, task, epoch


async def restore(maintenance, backup):
    envelope = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, envelope.report.restore_id, envelope.review_digest
    )
    return envelope


@pytest.mark.parametrize("case", ["missing_original", "dispatch_disabled_after_backup"])
async def test_missing_history_or_a_later_dispatch_policy_cannot_authorize_replay(
    tmp_path, monkeypatch, case
):
    project = tmp_path / "project"
    maintenance, backup, goal, _, epoch = await queued_backup(tmp_path, project, monkeypatch)
    if case == "missing_original":
        (tmp_path / "zeek.db").rename(tmp_path / "offline-original.db")
    else:
        # Open for controls only; no worker can claim the queued task.
        app = create_app(maintenance.settings, start_executor=False)
        async with app.router.lifespan_context(app), open_local(app) as client:
            state = await client.get(ROOT)
            saved = await client.patch(
                ROOT,
                json={"database_epoch": epoch, "dispatch_enabled": False},
                headers={**key("disable-dispatch"), "If-Match": state.headers["etag"]},
            )
            assert saved.status_code == 200, saved.text
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, []) as (_, client, _, _, calls):
        path = f"{ROOT}/objectives/{goal}"
        detail = await client.get(path)
        review = (await client.get(path + "/restore-review")).json()
        assert review["eligibility"] == (
            "history_unavailable" if case == "missing_original" else "scope_changed"
        )
        assert not (await client.get(ROOT)).json()["dispatch_enabled"]
        denied = await client.post(
            path + "/resume",
            json=decision(review, "Continue."),
            headers={**key("reject"), "If-Match": detail.headers["etag"]},
        )
        assert denied.status_code == 409 and not calls


def decision(review, instruction):
    return {
        "database_epoch": review["database_epoch"],
        "restore_review": {
            "restore_id": review["restore_id"],
            "review_digest": review["review_digest"],
            "remaining_instruction": instruction,
        },
    }


async def test_stop_committed_only_in_wal_is_reviewed_and_rescue_bytes_are_preserved(
    tmp_path, monkeypatch
):
    maintenance, backup, goal, _, epoch = await queued_backup(
        tmp_path, tmp_path / "project", monkeypatch
    )
    database = tmp_path / "zeek.db"
    wal = tmp_path / "zeek.db-wal"
    frozen = tmp_path / "offline-files"
    frozen.mkdir()
    path = f"{ROOT}/objectives/{goal}"
    with closing(sqlite3.connect(database)) as reader:
        reader.execute("BEGIN")
        assert reader.execute(
            "SELECT intent FROM zeek_hyper_objectives WHERE id=?", (goal,)
        ).fetchone() == ("active",)
        app = create_app(maintenance.settings, start_executor=False)
        async with app.router.lifespan_context(app), open_local(app) as client:
            obj = await client.get(path)
            stopped = await client.post(
                path + "/stop",
                json={"database_epoch": epoch},
                headers={**key("stop-in-wal"), "If-Match": obj.headers["etag"]},
            )
            assert stopped.status_code == 202
        assert wal.stat().st_size > 0
        for file in (database, wal):
            shutil.copyfile(file, frozen / file.name)
    with closing(
        sqlite3.connect((frozen / database.name).as_uri() + "?immutable=1", uri=True)
    ) as main:
        assert main.execute(
            "SELECT intent FROM zeek_hyper_objectives WHERE id=?", (goal,)
        ).fetchone() == ("active",)
    for file in (database, wal):
        shutil.copyfile(frozen / file.name, file)
    envelope = await restore(maintenance, backup)
    rescue = Path(envelope.report.rescue_directory)
    for file in (database, wal):
        assert (rescue / file.name).read_bytes() == (frozen / file.name).read_bytes()
    app = create_app(maintenance.settings, start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as client:
        review = (await client.get(path + "/restore-review")).json()
        assert review["backup_intent"] == "active" and review["last_known_intent"] == "stopped"
        assert (
            review["eligibility"] == "stopped"
            and (await client.get(path)).json()["intent"] == "stopped"
        )


@pytest.mark.parametrize("case", ["continue", "replaced_root", "stopped_while_reviewing"])
async def test_only_reviewed_remaining_work_can_restart_in_the_same_objective(
    tmp_path, monkeypatch, case
):
    project = tmp_path / "project"
    maintenance, backup, goal, task, old_epoch = await queued_backup(tmp_path, project, monkeypatch)
    envelope = await restore(maintenance, backup)
    path = f"{ROOT}/objectives/{goal}"
    task_path = f"{ROOT}/tasks/{task}"
    remaining = f'{REMAINING} in "{project}".'
    plans = [{"outcome": REMAINING, "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plans) as (app, client, _, _, calls):
        detail = await client.get(path)
        assert (
            detail.json()["review_required"]
            and detail.json()["restore_id"] == envelope.report.restore_id
        )
        review = (await client.get(path + "/restore-review")).json()
        assert (
            review["eligibility"] == "new_instruction_allowed"
            and review["database_epoch"] != old_epoch
        )
        (item,) = review["items"]
        assert item["task_id"] == task and item["last_known"]["run_count"] == 0
        assert item["backup"]["workspace_root"] == str(project)
        version = detail.headers["etag"]
        task_version = (await client.get(task_path)).json()["version"]
        ignored = await client.post(
            task_path + "/resume",
            headers={**key("unreviewed-task"), "If-Match": f'"{task_version}"'},
            json={"objective_id": goal, "database_epoch": review["database_epoch"]},
        )
        assert ignored.status_code == 409
        headers = {**key("review-decision"), "If-Match": version}
        valid = decision(review, remaining)
        for field, value in (
            ("review_digest", "sha256:" + "0" * 64),
            ("restore_id", "another_restore"),
        ):
            changed = {**valid, "restore_review": {**valid["restore_review"], field: value}}
            stale = await client.post(
                path + "/resume", headers={**headers, **key(field)}, json=changed
            )
            assert stale.status_code == 409
        if case == "replaced_root":
            project.rename(tmp_path / "original-project")
            project.mkdir()
        elif case == "stopped_while_reviewing":
            stop = await client.post(
                path + "/stop",
                json={"database_epoch": review["database_epoch"]},
                headers={**key("stop"), "If-Match": version},
            )
            assert stop.status_code == 202
        reply = await client.post(path + "/resume", headers=headers, json=valid)
        if case != "continue":
            assert reply.status_code == (412 if case == "stopped_while_reviewing" else 409), (
                reply.text
            )
            assert (await client.get(path)).json()["review_required"] and not calls
            return
        assert reply.status_code == 202, reply.text
        assert not reply.json()["review_required"] and reply.json()["id"] == goal
        changed_view = await client.post(
            path + "/resume", headers=headers, json=valid, params={"plan_view": "summary"}
        )
        assert changed_view.status_code == 409
        assert (
            await client.post(path + "/resume", headers=headers, json=valid)
        ).json() == reply.json()
        current = await wait_task(app, client, goal, "dispatched")
        work = (await client.get(f"{ROOT}/tasks/{current['id']}")).json()
        await wait_status(client, work["run_id"], "succeeded")
        assert len([c for c in calls if "Propose the outcomes" in c]) == 1
        assert all(OLD not in c for c in calls)
        assert any(REMAINING in c for c in calls)
        history = (await client.get(path + "/inputs")).json()["items"]
        assert (
            len(
                [
                    row
                    for row in history
                    if row["issuer_kind"] == "user" and row["text"] == remaining
                ]
            )
            == 1
        )
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 1
    async with dispatch_service(tmp_path, plans) as (_, client, _, _, calls):
        assert (
            await client.post(path + "/resume", headers=headers, json=valid)
        ).json() == reply.json()
        assert not calls


async def test_later_file_effect_and_stop_remain_visible_without_replaying_the_backup(
    tmp_path, monkeypatch
):
    project = tmp_path / "ledger"
    maintenance, backup, goal, task, epoch = await queued_backup(
        tmp_path, project, monkeypatch, can_write=True
    )
    calls = []

    async def write_once(body):
        calls.append(body)
        if len(calls) == 1:
            return tool_stream([("write_file", {"path": "receipt.txt", "content": "posted once"})])
        if len(calls) == 2:
            return tool_stream([("read_file", {"path": "receipt.txt"})])
        if len(calls) == 3:
            return tool_stream([("submit_verification", submission(paths=["receipt.txt"]))])
        return chat_stream()

    path = f"{ROOT}/objectives/{goal}"
    async with dispatch_service(tmp_path, [], main_reply=write_once) as (_, client, *_):
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        assert (project / "receipt.txt").read_text() == "posted once"
        version = (await client.get(path)).headers["etag"]
        stopped = await client.post(
            path + "/stop",
            json={"database_epoch": epoch},
            headers={**key("later-stop"), "If-Match": version},
        )
        assert stopped.status_code == 202
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, []) as (app, client, _, _, observed):
        detail = await client.get(path)
        review = (await client.get(path + "/restore-review")).json()
        assert review["eligibility"] == "stopped" and detail.json()["intent"] == "stopped"
        (diff,) = review["items"]
        assert diff["task_id"] == task
        assert diff["backup"]["run_count"] == 0 and diff["last_known"]["run_count"] == 1
        assert (
            diff["last_known"]["run_id"] == work["run_id"]
            and diff["last_known"]["run_status"] == "succeeded"
        )
        assert diff["last_known"]["succeeded_operations"] > 0
        files = f"{path}/restore-review/tasks/{task}/files"
        listed = await client.get(files)
        assert listed.status_code == 200, listed.text
        (output,) = listed.json()["items"]
        assert output["path"] == "receipt.txt" and output["backup"] is None
        assert (
            output["last_known"]["digest"] == "sha256:" + hashlib.sha256(b"posted once").hexdigest()
        )
        assert output["last_known"]["run_id"] == work["run_id"] and "current_state" not in output
        checked = await client.get(files, params={"file_id": output["id"]})
        assert checked.json()["items"][0]["current_state"] == "matches"
        assert (
            await client.get(files.replace(task, "other-task"), params={"file_id": output["id"]})
        ).status_code == 404
        assert (await client.get(files, params={"file_id": "hfile_" + "0" * 64})).status_code == 404
        assert (await client.get(files, params={"file_id": "../elsewhere.txt"})).status_code in {
            404,
            422,
        }
        denied = await client.post(
            path + "/resume",
            json=decision(review, "Write it again."),
            headers={**key("deny-replay"), "If-Match": detail.headers["etag"]},
        )
        assert denied.status_code == 409
        async with app.state.connections.business.engine.connect() as conn:
            assert await conn.scalar(select(func.count()).select_from(runs)) == 0
        assert (project / "receipt.txt").read_text() == "posted once" and not observed
        (project / "receipt.txt").write_text("edited since restore", encoding="utf-8")
        checked = await client.get(files, params={"file_id": output["id"]})
        assert checked.json()["items"][0]["current_state"] == "changed"
        assert (project / "receipt.txt").read_text() == "edited since restore" and not observed
        original = project / "receipt.txt"
        moved = project / "moved.txt"
        original.rename(moved)
        assert (await client.get(files, params={"file_id": output["id"]})).json()["items"][0][
            "current_state"
        ] == "missing"
        moved.rename(original)
        project.rename(tmp_path / "registered-root")
        project.mkdir()
        (project / "receipt.txt").write_text("posted once", encoding="utf-8")
        assert (await client.get(files, params={"file_id": output["id"]})).json()["items"][0][
            "current_state"
        ] == "unavailable"
