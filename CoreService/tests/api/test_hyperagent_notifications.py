"""Published workspace notifications retain the identity and authority of each native resource."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from tests.api.test_approvals import decide, request_approval
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import planner, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import edit, placements
from tests.api.test_hyperagent_targets import register as register_candidate
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.config import AppSettings
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance
from zeekagent.modules.storage.api.event_log import EventScope
from zeekagent.modules.storage.internal.persistence.hyperagent import notice_batches


async def page(client, **filters):
    result = await client.get(f"{ROOT}/notifications", params=filters)
    assert result.status_code == 200, result.text
    return result.json()


async def test_routed_proposal_keeps_title_without_creating_a_chat_reply(tmp_path):
    folder = tmp_path / "registered" / "project"
    proposals = [{"outcome": "Check the ledger", "workspace_reference": str(folder)}]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        await register_candidate(client, folder)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, f'Check the ledger in "{folder}".', "routed")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["work_item_count"] == 1
        chat = await client.get(
            f"{ROOT}/conversations/{detail['conversation_id']}", params={"include_activity": True}
        )
        assert chat.json()["title"] == "Split the delivery"
        assert chat.json()["unread"] == []


async def test_reopening_a_legacy_proposal_does_not_resurrect_an_invisible_reply(tmp_path):
    folder = tmp_path / "legacy" / "project"
    proposals = [{"outcome": "Check the ledger", "workspace_reference": str(folder)}]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        await register_candidate(client, folder)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, f'Check the ledger in "{folder}".', "legacy-plan")
        chat = (await wait_plan(client, goal, "proposed"))["conversation_id"]
        (choice,) = (await placements(client, goal))["items"]
    marker = {"message": "reply-" + choice["source_input_id"], "at": utc_now().isoformat()}
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as legacy:
        legacy.execute(
            "INSERT OR REPLACE INTO zeek_service_meta (key, value_json) VALUES (?, ?)",
            ("hyperagent.unread_reply:" + goal, json.dumps(marker)),
        )
        legacy.commit()
    async with planner(tmp_path, proposals) as (_, client, *_):
        response = await client.get(
            f"{ROOT}/conversations/{chat}", params={"include_activity": True}
        )
        assert response.json()["unread"] == []


async def test_answered_workspace_only_stays_in_decision_history(tmp_path):
    proposals = [{"outcome": "Verify the report", "workspace_reference": "project"}]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        await register_candidate(client, tmp_path / "north" / "project")
        await register_candidate(client, tmp_path / "south" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        release.set()
        goal = await accepted(client, epoch, "Verify the report for project.", "select-project")
        detail = await wait_plan(client, goal, "proposed")
        chat = f"{ROOT}/conversations/{detail['conversation_id']}"
        (choice,) = (await placements(client, goal))["items"]
        (notice,) = (await page(client, objective_id=goal, unread_only=True))["items"]
        assert notice["state"] == "pending"
        assert (await client.get(chat, params={"include_activity": True})).json()["unread"]
        response = await client.post(
            f"{ROOT}/objectives/{goal}/target-resolutions/{choice['id']}/answer",
            headers=edit("confirm", choice),
            json={"database_epoch": epoch, "text": "1"},
        )
        assert response.status_code == 200, response.text
        history = await page(client, objective_id=goal, include_reminder_count=True)
        assert history["items"][0]["state"] == "resolved"
        assert (history["unread_count"], history["reminder_count"]) == (0, 0)
        assert (await client.get(chat, params={"include_activity": True})).json()["unread"] == []


async def read(client, notice, epoch, request_id, **changes):
    return await client.post(
        f"{ROOT}/notifications/{notice['id']}/read",
        headers=key(request_id),
        json={"database_epoch": epoch, "semantic_revision": notice["semantic_revision"], **changes},
    )


async def test_choice_keeps_its_receipt_for_identical_candidates_and_links_to_only_its_subject(
    tmp_path,
):
    proposals = [
        {"outcome": outcome, "workspace_reference": "project"}
        for outcome in ("Check entries", "Check totals")
    ]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        await register_candidate(client, tmp_path / "north" / "project")
        await register_candidate(client, tmp_path / "south" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Check entries and totals for project.", "choose")
        await wait_plan(client, goal, "proposed")
        first, second = (await placements(client, goal))["items"]
        notice = next(n for n in (await page(client))["items"] if n["subject_id"] == second["id"])
        assert (await read(client, notice, epoch, "read-second")).status_code == 200
        assert {n["subject_id"] for n in (await page(client, pending_only=True))["items"]} == {
            first["id"],
            second["id"],
        }
        listing = (await placements(client, goal, resolution_id=second["id"]))["items"]
        assert [r["id"] for r in listing] == [second["id"]]
        endpoint = f"{ROOT}/objectives/{goal}/target-resolutions"
        lookup = {"database_epoch": epoch, "resolution_id": second["id"], "reference": "project"}
        unchanged = await client.post(endpoint, headers=edit("repeat", second), json=lookup)
        assert unchanged.status_code == 200, unchanged.text
        assert unchanged.json()["version"] == second["version"]
        assert [n["subject_id"] for n in (await page(client, unread_only=True))["items"]] == [
            first["id"]
        ]
        await register_candidate(client, tmp_path / "east" / "project")
        newer = await client.post(endpoint, headers=edit("refresh", unchanged.json()), json=lookup)
        assert newer.status_code == 200, newer.text
        changed = next(n for n in (await page(client))["items"] if n["id"] == notice["id"])
        assert changed["semantic_revision"] > changed["read_revision"]
        assert (await read(client, notice, epoch, "stale-read")).status_code == 409
        detail = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        paused = await client.post(
            f"{ROOT}/objectives/{goal}/pause",
            headers=edit("pause", detail),
            json={"database_epoch": epoch},
        )
        assert paused.status_code == 202, paused.text
        assert all(
            n["state"] == "unavailable" and n["source"] is None
            for n in (await page(client))["items"]
        )


async def test_reading_one_of_two_native_approvals_never_resolves_or_reads_its_peer(tmp_path):
    path = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Review entries", "workspace_reference": str(path)}],
        hold_execution=True,
    ) as (app, client, release, invoked, model_calls):
        workspace = await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{path}".', "goal")
        (work,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(invoked.wait(), 8)
        native = await app.state.runs.get(work["run_id"])
        scope = EventScope(exclude_deltas=True)
        after = await app.state.events.start(scope, cursor=None, initial="tail")
        b = await request_approval(app, native, "entry-b")
        snapshot = await page(client, objective_id=goal, include_event_position=True)
        a = await request_approval(app, native, "entry-a")
        assert (await request_approval(app, native, "entry-a")).id == a.id
        before = len(model_calls)
        result = await page(client, objective_id=goal)
        by_subject = {row["subject_id"]: row for row in result["items"]}
        assert set(by_subject) == {a.id, b.id} and result["unread_count"] == 2
        assert "event_position" not in result
        assert [item["subject_id"] for item in snapshot["items"]] == [b.id]
        published = {
            event.payload["notification_id"]: event
            for event in (await app.state.events.read(scope, after)).events
            if event.type == "hyper.notification.published"
        }
        earlier, later = (published[by_subject[item.id]["id"]] for item in (b, a))
        position = snapshot["event_position"]
        assert earlier.sequence <= position["sequence"] < later.sequence
        assert position["database_epoch"] == earlier.payload["database_epoch"] == epoch
        assert await page(client, limit=0) == {"items": [], "unread_count": 2, "next_cursor": None}
        one = await page(client, objective_id=goal, limit=1)
        next_page = await page(client, objective_id=goal, limit=1, cursor=one["next_cursor"])
        assert {one["items"][0]["id"], next_page["items"][0]["id"]} == {
            n["id"] for n in result["items"]
        }
        changed_scope = await client.get(
            f"{ROOT}/notifications", params={"cursor": one["next_cursor"]}
        )
        assert changed_scope.status_code == 400
        first, second = by_subject[a.id], by_subject[b.id]
        for notice in (first, second):
            assert notice["purpose"] == "approval" and notice["state"] == "pending"
            source = notice["source"]
            assert (source["workspace_id"], source["task_id"], source["session_id"]) == (
                workspace["id"],
                work["id"],
                work["session_id"],
            )
            assert (source["id"], source["run_id"], source["generation"]) == (
                notice["subject_id"],
                native.id,
                native.generation,
            )
        stale = await read(client, first, epoch, "wrong-revision", semantic_revision=99)
        assert stale.status_code == 409, stale.text
        marked = await read(client, first, epoch, "read-one")
        assert marked.status_code == 200, marked.text
        assert (await read(client, first, epoch, "read-one")).json() == marked.json()
        assert (await read(client, first, "old-database", "read-one")).status_code == 409
        unread = await page(client, objective_id=goal, unread_only=True)
        assert [r["id"] for r in unread["items"]] == [second["id"]]
        pending = await page(client, objective_id=goal, pending_only=True, limit=1)
        assert pending["unread_count"] == 1
        pending_next = await page(
            client, objective_id=goal, pending_only=True, limit=1, cursor=pending["next_cursor"]
        )
        assert {pending["items"][0]["id"], pending_next["items"][0]["id"]} == {
            first["id"],
            second["id"],
        }
        mixed = await client.get(
            f"{ROOT}/notifications", params={"objective_id": goal, "cursor": pending["next_cursor"]}
        )
        assert mixed.status_code == 400
        assert (await client.get(f"/api/v1/approvals/{a.id}")).json()["status"] == "pending"
        approved = await decide(client, a)
        assert approved.status_code == 200, approved.text
        again = {r["id"]: r for r in (await page(client, objective_id=goal))["items"]}
        assert again[first["id"]]["state"] == "resolved"
        assert (
            again[second["id"]]["state"] == "pending" and again[second["id"]]["read_revision"] == 0
        )
        outstanding = await page(client, objective_id=goal, pending_only=True, limit=1)
        assert [row["id"] for row in outstanding["items"]] == [second["id"]]
        assert outstanding["next_cursor"] is None
        assert len(model_calls) == before
        chat = (await client.get(f"{ROOT}/objectives/{goal}")).json()["conversation_id"]
        card = (
            await client.get(f"{ROOT}/conversations/{chat}", params={"include_activity": True})
        ).json()
        (group,) = card["unread"]
        assert group["objective_id"] == goal
        seen = await client.post(
            f"{ROOT}/conversations/{chat}/read",
            headers=key("view-pending"),
            json={"database_epoch": epoch, "objective_id": goal, "token": group["token"]},
        )
        assert seen.status_code == 204, seen.text
        assert (await page(client, objective_id=goal, unread_only=True))["items"] == []
        assert [
            item["id"]
            for item in (await page(client, objective_id=goal, pending_only=True))["items"]
        ] == [second["id"]]
        assert (await client.get(f"/api/v1/approvals/{b.id}")).json()["status"] == "pending"
        assert len(model_calls) == before
        rejected = await decide(client, b, decision="reject", key="other-review")
        assert rejected.status_code == 200, rejected.text
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == []
        release.set()


async def test_nearby_workspace_replies_share_one_stage_with_both_original_messages(
    tmp_path, monkeypatch
):
    instant = utc_now()
    monkeypatch.setattr(notice_batches, "utc_now", lambda: instant)
    roots = [tmp_path / name / "project" for name in ("ledger", "payments")]
    proposals = [
        {"outcome": f"Review {p.parent.name}", "workspace_reference": str(p)} for p in roots
    ]
    async with dispatch_service(tmp_path, proposals, hold_execution=True) as (
        app,
        client,
        release,
        _,
        calls,
    ):
        for p in roots:
            await register(client, p)
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client,
            epoch,
            "\n".join(f'Inspect "{p}".' for p in roots),
            "both",
        )
        tasks = await dispatched(client, goal, 2)
        await asyncio.gather(*(wait_status(client, t["run_id"], "running") for t in tasks))
        assert not (await page(client, objective_id=goal))["items"]
        release.set()
        await asyncio.gather(*(wait_status(client, t["run_id"], "succeeded") for t in tasks))
        calls_after = len(calls)
        assert not (await page(client, objective_id=goal))["items"]
        instant += notice_batches.WINDOW
        app.state.connections.business.notification_queue_changed.set()
        async with asyncio.timeout(4):
            while True:
                committed = app.state.connections.business.events_committed
                items = (await page(client, objective_id=goal))["items"]
                if items:
                    break
                await committed.wait()
        (stage,) = items
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == []
        assert (
            stage["purpose"] == "stage"
            and stage["source_count"] == 2
            and stage["state"] == "recorded"
        )
        path = f"{ROOT}/notifications/{stage['id']}/sources"
        first = (await client.get(path, params={"limit": 1})).json()
        second = (
            await client.get(path, params={"limit": 1, "cursor": first["next_cursor"]})
        ).json()
        links = [part["items"][0]["source"] for part in (first, second)]
        assert all(s["kind"] == "message" for s in links) and not second["next_cursor"]
        assert "stage_previews" not in stage
        assert (await read(client, stage, epoch, "read-stage-reply")).status_code == 200
        (transcript_stage,) = (await page(client, objective_id=goal, include_stage_previews=True))[
            "items"
        ]
        assert transcript_stage["id"] == stage["id"]
        assert transcript_stage["read_revision"] == stage["semantic_revision"]
        assert transcript_stage["stage_previews"] == links
        assert all(link["label"] for link in links)
        for item in tasks:
            info = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
            native = info["execution"]["delivery"]
            (source,) = [s for s in links if s["task_id"] == item["id"]]
            assert (source["id"], source["version"], source["digest"], source["session_id"]) == (
                native["message_id"],
                native["message_version"],
                native["message_digest"],
                item["session_id"],
            )
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"
        assert len(calls) == calls_after


async def test_native_question_is_actionable_before_acknowledgement_and_survives_restart(tmp_path):
    folder = tmp_path / "ledger"
    proposals = [{"outcome": "Review the selected period", "workspace_reference": str(folder)}]
    asked = False

    async def respond(_):
        nonlocal asked
        if not asked:
            asked = True
            return tool_stream([("ask_user", {"prompt": "Which ledger period?"})])
        return chat_stream()

    async with dispatch_service(tmp_path, proposals, main_reply=respond) as (_, client, *_):
        await register(client, folder)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{folder}".', "question")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "waiting_input")
        (question,) = (await client.get(f"/api/v1/runs/{task['run_id']}/questions")).json()["items"]
        (notice,) = (await page(client, objective_id=goal))["items"]
        assert (notice["purpose"], notice["source"]["id"], notice["source"]["label"]) == (
            "question",
            question["id"],
            question["prompt"],
        )
        assert (await read(client, notice, epoch, "read-question")).status_code == 200
    async with dispatch_service(tmp_path, proposals, main_reply=respond) as (_, client, *_):
        (restored,) = (await page(client, objective_id=goal))["items"]
        assert (
            restored["id"] == notice["id"]
            and restored["read_revision"] == notice["semantic_revision"]
        )
        assert restored["state"] == "pending"
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == [restored]
        await answer(client, task["run_id"], question, "September")
        await wait_status(client, task["run_id"], "succeeded")
        seen = next(
            n for n in (await page(client, objective_id=goal))["items"] if n["id"] == notice["id"]
        )
        assert seen["state"] == "resolved" and seen["source"] is None
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == []


async def test_startup_recovers_missing_notices_only_for_unanswered_workspace_choices(tmp_path):
    proposals = [
        {"outcome": name, "workspace_reference": "project"}
        for name in ("Review tax", "Review sales")
    ]
    async with planner(tmp_path, proposals) as (_, client, _, _, release):
        release.set()
        await register_candidate(client, tmp_path / "a" / "project")
        await register_candidate(client, tmp_path / "b" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Review tax and sales for project.", "legacy")
        await wait_plan(client, goal, "proposed")
        addressed, pending = (await placements(client, goal))["items"]
        answered = await client.post(
            f"{ROOT}/objectives/{goal}/target-resolutions/{addressed['id']}/answer",
            headers=edit("answer", addressed),
            json={"database_epoch": epoch, "text": "1"},
        )
        assert answered.status_code == 200
        notices = {n["subject_id"]: n["id"] for n in (await page(client))["items"]}
    # Recreate a pre-inbox database. The native choices and their decision history remain intact.
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as legacy:
        legacy.execute("DELETE FROM zeek_hyper_notifications WHERE objective_id = ?", (goal,))
        legacy.commit()
    async with planner(tmp_path, proposals) as (app, client, *_):
        async with asyncio.timeout(3):
            while True:
                committed = app.state.connections.business.events_committed
                rows = (await page(client, objective_id=goal))["items"]
                if rows:
                    break
                await committed.wait()
        (recovered,) = rows
        assert recovered["id"] == notices[pending["id"]] and recovered["state"] == "pending"
        assert recovered["source"]["id"] == pending["id"] and recovered["read_revision"] == 0


async def test_continuous_replies_keep_the_first_deadline_across_a_service_restart(
    tmp_path, monkeypatch
):
    origin = instant = utc_now()
    monkeypatch.setattr(notice_batches, "utc_now", lambda: instant)
    permits = asyncio.Queue()

    async def release_one(_):
        await permits.get()
        return chat_stream()

    roots = [tmp_path / str(index) / "project" for index in range(4)]
    plan = [
        {"outcome": f"Review ledger {index}", "workspace_reference": str(path)}
        for index, path in enumerate(roots)
    ]
    async with dispatch_service(tmp_path, plan, main_reply=release_one) as (app, client, *_):
        for path in roots:
            await register(client, path)
        goal = await accepted(
            client,
            await allow_dispatch(client),
            "\n".join(f'Inspect "{p}".' for p in roots),
            "timed",
        )
        await dispatched(client, goal, len(roots))
        for finished in range(1, 5):
            instant = origin + timedelta(milliseconds=800 * (finished - 1))
            permits.put_nowait(True)
            async with asyncio.timeout(8):
                while True:
                    committed = app.state.connections.business.events_committed
                    tasks = await task_rows(client, goal)
                    if sum(t["activity"] == "execution_finished" for t in tasks) == finished:
                        break
                    await committed.wait()
        assert not (await page(client, objective_id=goal))["items"]
    # The fourth reply arrived at 2.4s. A trailing debounce would still wait until 3.4s.
    instant = origin + timedelta(seconds=3)
    async with dispatch_service(tmp_path, plan) as (app, client, _, _, calls):
        async with asyncio.timeout(3):
            while True:
                committed = app.state.connections.business.events_committed
                rows = (await page(client, objective_id=goal))["items"]
                if rows:
                    break
                await committed.wait()
        (batch,) = rows
        assert batch["purpose"] == "stage" and batch["source_count"] == len(roots)
        assert not calls


@pytest.mark.parametrize("case", ["read", "unread", "legacy"])
async def test_activated_backup_preserves_read_history_and_fences_old_notification_actions(
    tmp_path, case
):
    plan = [{"outcome": "Review a ledger", "workspace_reference": "project"}]
    async with planner(tmp_path, plan) as (_, client, _, _, release):
        release.set()
        await register_candidate(client, tmp_path / "a" / "project")
        await register_candidate(client, tmp_path / "b" / "project")
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Review a ledger for project.", "restore")
        await wait_plan(client, goal, "proposed")
        (notice,) = (await page(client, objective_id=goal))["items"]
        assert notice["state"] == "pending"
        if case == "read":
            assert (await read(client, notice, epoch, "receipt")).status_code == 200
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    restored = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, restored.report.restore_id, restored.review_digest
    )
    if case == "legacy":
        # Earlier versions kept restored notifications published and only recorded held goal IDs.
        with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
            row = db.execute(
                "SELECT value_json FROM zeek_service_meta WHERE key='database_restore'"
            ).fetchone()
            envelope = json.loads(row[0])
            envelope["report"].pop("coordination_review_digest")
            envelope["review_digest"] = content_digest(envelope["report"])
            db.execute(
                "UPDATE zeek_service_meta SET value_json=? WHERE key='database_restore'",
                (json.dumps(envelope),),
            )
            db.execute("DELETE FROM zeek_hyper_transitions WHERE action='compare_restore'")
            db.execute(
                "UPDATE zeek_hyper_notifications SET status='published' "
                "WHERE status='restore_history'"
            )
    async with planner(tmp_path, plan) as (_, client, *_):
        if case == "legacy":
            review_path = f"{ROOT}/objectives/{goal}/restore-review"
            review = (await client.get(review_path)).json()
            assert review["comparison"] == "legacy_report" and review["review_digest"] is None
            assert (
                await client.get(review_path, params={"cursor": "previous.page"})
            ).status_code == 400
        result = await page(client, objective_id=goal)
        (held,) = result["items"]
        assert held["id"] == notice["id"] and result["unread_count"] == 0
        assert held["state"] == "review_required" and held["source"] is None
        assert (await page(client, objective_id=goal, pending_only=True))["items"] == []
        assert (await page(client, objective_id=goal, unread_only=True))["items"] == []
        stale = await read(client, notice, epoch, "receipt")
        assert (
            stale.status_code == 409
            and stale.json()["error"]["details"]["reason"] == "database_epoch_changed"
        )
