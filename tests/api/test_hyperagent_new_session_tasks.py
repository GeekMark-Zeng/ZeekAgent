"""Start distinct, scoped work in a user-designated native conversation."""

import asyncio
import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.api.test_forks import fork, preview
from tests.api.test_hyperagent_adoptions import ordinary
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    control,
    dispatch_service,
    register,
    task_rows,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_live_adoptions import start_private
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_restore_review import restore
from tests.api.test_hyperagent_restore_tasks import scoped
from tests.api.test_hyperagent_targets import edit, placements
from tests.api.test_session_starts import wait_job
from tests.integration.test_models import chat_stream
from zeekagent.adapters.engines.langgraph.memory.internal.application.memory_extraction import (
    MemoryExtractionService,
)
from zeekagent.config import AppSettings
from zeekagent.domain.serialization import content_digest
from zeekagent.service.internal.application.database_maintenance import DatabaseMaintenance


@pytest.mark.parametrize(
    "template",
    [
        "Start a new task in session {session}: inspect NEW_PALLET_58.",
        "For {session}: start a new independent task to inspect NEW_PALLET_58.",
        "Start a new task in session {session}:\nRead the pallet counts.\nInspect NEW_PALLET_58.",
        "\u8bf7\u5728\u4f1a\u8bdd {session} \u4e2d\u65b0\u5efa"
        "\u72ec\u7acb\u4efb\u52a1\uff1a\u6838\u5bf9 NEW_PALLET_58\u3002",
    ],
    ids=["explicit-session", "addressed", "multiline", "chinese"],
)
async def test_explicit_new_task_reuses_only_the_conversation(tmp_path, template):
    plan = [{"outcome": "Inspect NEW_PALLET_58", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, _, _, requests):
        space = await register(client, tmp_path / "port")
        old = await ordinary(client, space, "PRIVATE_ORIGINAL_74", strategy="goal")
        session = old["session_id"]
        prior = (await client.get(f"/api/v1/sessions/{session}/developments")).json()["items"]
        epoch = await allow_dispatch(client)
        body = {
            "text": template.format(session=session),
            "database_epoch": epoch,
            "execution_settings": {"verification_strategy": "standard", "permission_level": "full"},
        }
        endpoint = ROOT + "/objectives"
        first = await client.post(endpoint, headers=key("new-task"), json=body)
        assert first.status_code == 202, first.text
        goal = first.json()["objective_id"]
        await wait_plan(client, goal, "proposed")
        (target,) = (await placements(client, goal))["items"]
        assert target["basis"] == "existing_session", target
        assert target["original_execution_ref"] == session and not target.get(
            "existing_task_required"
        )
        assert "adoption_run_id" not in target
        (work,) = await dispatched(client, goal, 1)
        run = await wait_status(client, work["run_id"], "succeeded")
        assert work["session_id"] == session and work["development_id"] != old["development_id"]
        assert work["execution"]["verification_strategy"] == "standard"
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        assert (await client.get(f"/api/v1/runs/{old['id']}")).json() == old
        devs = (await client.get(f"/api/v1/sessions/{session}/developments")).json()["items"]
        assert len(devs) == 2 and prior[0] in devs
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1
        actual = [r for r in requests if "NEW_PALLET_58" in r and "Propose the outcomes" not in r]
        assert actual and all("PRIVATE_ORIGINAL_74" not in r for r in actual)
        assert (
            await client.post(endpoint, headers=key("new-task"), json=body)
        ).json() == first.json()
        assert [r["id"] for r in await task_rows(client, goal)] == [work["id"]]


async def test_new_task_waits_for_its_busy_session_without_consuming_an_extra_seat(tmp_path):
    plan = [{"outcome": "Inspect NEW_BERTH_23", "workspace_reference": None}]
    entered, release = asyncio.Event(), asyncio.Event()

    async def answer(body):
        messages = str(body["messages"])
        title_request = "Generate a concise conversation title" in messages
        if "PRIVATE_BUSY_16" in messages and not title_request:
            entered.set()
            await release.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plan, main_reply=answer) as (_, client, *_):
        workspace = await register(client, tmp_path / "quay")
        epoch = await allow_dispatch(client)
        original = await start_private(client, workspace, "PRIVATE_BUSY_16")
        try:
            await asyncio.wait_for(entered.wait(), 8)
            active = (await client.get(f"/api/v1/runs/{original}")).json()
            session = active["session_id"]
            message = f"Start a new task in session {session}: inspect NEW_BERTH_23."
            goal = await accepted(client, epoch, message, "wait-for-session")
            await wait_plan(client, goal, "proposed")
            (waiting,) = await task_rows(client, goal)
            assert waiting["activity"] == "waiting_session"
            filtered = await client.get(ROOT + "/tasks", params={"activity": "waiting_session"})
            assert filtered.status_code == 200 and [r["id"] for r in filtered.json()["items"]] == [
                waiting["id"]
            ]
            slots = (await client.get(ROOT)).json()["capacity"]
            assert (
                slots["foreground_active"] == 1
                and slots["managed_reserved"] == slots["managed_executing"] == 0
            )
            (target,) = (await placements(client, goal))["items"]
            assert (
                await client.get(
                    ROOT + "/adoption-candidates", params={"resolution_id": target["id"]}
                )
            ).json()["items"] == []
            rejected = await client.post(
                f"{ROOT}/objectives/{goal}/adoptions",
                headers=edit("wrong-action", target),
                json={
                    "database_epoch": epoch,
                    "resolution_id": target["id"],
                    "run_id": original,
                    "source_version": "old",
                },
            )
            assert rejected.status_code == 409
            assert (
                not (await client.get(f"/api/v1/runs/{original}"))
                .json()
                .get("pending_hyper_adoption")
            )
            neighboring = tmp_path / "storage" / "stores"
            await register(client, neighboring)
            plan[:] = [{"outcome": "Check storage bins", "workspace_reference": str(neighboring)}]
            other = await accepted(client, epoch, f'For "{neighboring}": check bins.', "other")
            (independent,) = await dispatched(client, other, 1)
            await wait_status(client, independent["run_id"], "succeeded")
            assert independent["session_id"] != session
            assert (await task_rows(client, goal))[0]["activity"] == "waiting_session"
        finally:
            release.set()
        finished = await wait_status(client, original, "succeeded")
        (new,) = await dispatched(client, goal, 1)
        await wait_status(client, new["run_id"], "succeeded")
        assert (finished["id"], finished["generation"]) == (original, active["generation"])
        assert new["session_id"] == session and new["development_id"] != finished["development_id"]


async def test_new_task_can_name_the_session_of_another_goal_without_extending_it(tmp_path):
    path = tmp_path / "dock"
    plan = [{"outcome": "Check original rates", "workspace_reference": str(path)}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        await register(client, path)
        epoch = await allow_dispatch(client)
        first = await accepted(client, epoch, f'For "{path}": check ORIGINAL_RATES.', "first")
        (previous,) = await dispatched(client, first, 1)
        await wait_status(client, previous["run_id"], "succeeded")
        plan[:] = [{"outcome": "Inspect NEXT_WEEK", "workspace_reference": None}]
        instruction = f"For {previous['session_id']}: start a new task to inspect NEXT_WEEK."
        second = await accepted(client, epoch, instruction, "other-goal")
        assert second != first
        await wait_plan(client, second, "proposed")
        (fresh,) = await dispatched(client, second, 1)
        await wait_status(client, fresh["run_id"], "succeeded")
        assert (
            fresh["session_id"] == previous["session_id"]
            and fresh["development_id"] != previous["development_id"]
        )
        await control(client, second, epoch, "stop")
        assert (await client.get(f"{ROOT}/tasks/{previous['id']}")).json()["intent"] == "active"
        assert len((await client.get(f"{ROOT}/objectives/{first}/inputs")).json()["items"]) == 1
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_new_managed_development_in_a_fork_does_not_send_inherited_private_text(tmp_path):
    plan = [{"outcome": "Inspect FRESH_ACCOUNT_41", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (_, client, _, _, requests):
        workspace = await register(client, tmp_path / "accounting")
        old = await ordinary(client, workspace, "PRIVATE_FORK_BANK_79")
        original = old["session_id"]
        messages = (await client.get(f"/api/v1/sessions/{original}/messages")).json()["items"]
        last = next(m for m in messages if m["role"] == "assistant")
        prepared = await preview(client, original, SimpleNamespace(**last))
        response, _ = await fork(client, original, prepared)
        completed = await wait_job(client, response["job_id"])
        child = completed["result"]["session_id"]
        assert (
            "PRIVATE_FORK_BANK_79" in (await client.get(f"/api/v1/sessions/{child}/messages")).text
        )
        epoch = await allow_dispatch(client)
        start = len(requests)
        goal = await accepted(
            client, epoch, f"Start a new task in session {child}: inspect FRESH_ACCOUNT_41.", "new"
        )
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        sent = [
            r
            for r in requests[start:]
            if "FRESH_ACCOUNT_41" in r and "Propose the outcomes" not in r
        ]
        assert sent and all("PRIVATE_FORK_BANK_79" not in r for r in sent)
        assert task["session_id"] == child


async def test_restart_and_refinement_keep_a_pending_session_destination(tmp_path, monkeypatch):
    root = tmp_path / "freight"
    plan = [{"outcome": "Check freight notes", "workspace_reference": None}]
    claims = []
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (app, client, *_):
        workspace = await register(client, root)
        prior = await ordinary(client, workspace, "Previous freight count")
        epoch = await allow_dispatch(client)
        with monkeypatch.context() as parked:
            parked.setattr(
                app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
            )
            original = f"Start a new task in session {prior['session_id']}: review FREIGHT_55."
            goal = await accepted(client, epoch, original, "first")
            await wait_plan(client, goal, "proposed")
            (initial,) = (await placements(client, goal))["items"]
            assert initial["basis"] == "existing_session"
            await control(client, goal, epoch, "pause")
    async with dispatch_service(tmp_path, plan, source_assignments=claims) as (_, client, *_):
        note = "Also check the departure date DATE_42."
        plan[0]["outcome"] = "Verify the freight notes and departure date"
        claims[:] = [
            dict(input_revision=n, quote=quote, owner_index=0, participant_indices=[0])
            for n, quote in enumerate([original, note], 1)
        ]
        result = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("refine"),
            json={"database_epoch": epoch, "text": note},
        )
        assert result.status_code == 202, result.text
        await control(client, goal, epoch, "resume")
        await wait_plan(client, goal, "proposed")
        (updated,) = (await placements(client, goal, input_revision=2))["items"]
        assert (updated["basis"], updated["original_execution_ref"], updated["work_item_id"]) == (
            "existing_session",
            prior["session_id"],
            initial["work_item_id"],
        )
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        assert (
            work["session_id"] == prior["session_id"]
            and work["development_id"] != prior["development_id"]
        )
        texts = (await client.get(f"/api/v1/sessions/{work['session_id']}/messages")).text
        assert original in texts and note in texts


async def test_missing_destination_and_empty_or_conflicting_instructions_create_no_work(tmp_path):
    async with dispatch_service(tmp_path, []) as (_, client, *_):
        space = await register(client, tmp_path / "quay")
        old = await ordinary(client, space, "Inspect prior notes")
        session = old["session_id"]
        epoch = await allow_dispatch(client)
        missing = "session_" + "0" * 32
        messages = [
            (404, f"Start a new task in session {missing}: inspect the invoice."),
            (422, f"Start a new task in session {session}:"),
            (
                409,
                f"Start a new task in session {session}: count.\n"
                f"Continue session {session}: audit.",
            ),
        ]
        messages.append((422, f"For {session}: start a new independent task."))
        for index, (status, message) in enumerate(messages):
            response = await client.post(
                ROOT + "/objectives",
                headers=key(f"invalid-{index}"),
                json={"database_epoch": epoch, "text": message},
            )
            assert response.status_code == status, response.text
        assert not (await client.get(ROOT + "/objectives")).json()["items"]
        assert len((await client.get(f"/api/v1/sessions/{session}/runs")).json()["items"]) == 1


@pytest.mark.parametrize("change", ["widen", "archive"])
async def test_pending_destination_is_rechecked_before_native_admission(
    tmp_path, monkeypatch, change
):
    plan = [{"outcome": "Inspect customs notes", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        workspace = await register(client, tmp_path / "customs")
        old = await ordinary(client, workspace, "Private customs notes")
        session = old["session_id"]
        address = f"/api/v1/sessions/{session}"
        epoch = await allow_dispatch(client)
        with monkeypatch.context() as parked:
            parked.setattr(
                app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
            )
            goal = await accepted(
                client, epoch, f"Start a new task in session {session}: inspect customs.", "new"
            )
            await wait_plan(client, goal, "proposed")
            await control(client, goal, epoch, "pause")
            current = await client.get(address)
            updated = await client.patch(
                address,
                headers={"If-Match": current.headers["etag"]},
                json={"permission_level": "full"} if change == "widen" else {"archived": True},
            )
            assert updated.status_code == 200, updated.text
        await control(client, goal, epoch, "resume")
        if change == "archive":
            blocked = await wait_task(app, client, goal, "dispatch_blocked")
            detail = (await client.get(f"{ROOT}/tasks/{blocked['id']}")).json()
            assert detail["dispatch_reason"] == "session_destination_changed" and not detail.get(
                "run_id"
            )
            assert len((await client.get(address + "/runs")).json()["items"]) == 1
        else:
            (new,) = await dispatched(client, goal, 1)
            run = await wait_status(client, new["run_id"], "succeeded")
            assert run["execution_limit"]["authorized_permission"] == "workspace_readonly"
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert (await client.get(address)).json()["permission_level"] == "full"


async def test_backup_cannot_reauthorize_a_pending_session_destination(tmp_path, monkeypatch):
    plan = [{"outcome": "Inspect the waybill", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan) as (app, client, *_):
        bay = await register(client, tmp_path / "warehouse")
        prior = await ordinary(client, bay, "Review previous waybills")
        epoch = await allow_dispatch(client)
        with monkeypatch.context() as parked:
            parked.setattr(
                app.state.dispatcher.managed.journal, "reserve", AsyncMock(return_value=None)
            )
            message = f"Start a new task in session {prior['session_id']}: inspect the waybill."
            goal = await accepted(client, epoch, message, "before-backup")
            await wait_plan(client, goal, "proposed")
            (target,) = (await placements(client, goal))["items"]
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    await restore(maintenance, backup)
    async with dispatch_service(tmp_path, []) as (_, client, _, _, model_calls):
        path = f"{ROOT}/objectives/{goal}"
        review = (await client.get(path + "/restore-review")).json()
        (item,) = review["items"]
        assert item["task_id"] == target["work_item_id"] and not item.get("permission_ceiling")
        status = await client.get(path)
        result = await client.post(
            path + "/resume",
            headers={**key("resume-old-authorization"), "If-Match": status.headers["etag"]},
            json=scoped(review, item["task_id"], "Inspect the waybill now."),
        )
        assert result.status_code == 409, result.text
        runs = await client.get(f"/api/v1/sessions/{prior['session_id']}/runs")
        assert [r["id"] for r in runs.json()["items"]] == [prior["id"]]
        assert not model_calls


async def test_background_extraction_uses_only_the_independent_developments_messages(tmp_path):
    marker = "PRIVATE_EARLIER_WAYBILL_22"
    async with dispatch_service(tmp_path, []) as (_, client, *_):
        workspace = await register(client, tmp_path / "yard")
        old = await ordinary(client, workspace, marker)
    prompts = []

    def extract(body):
        prompts.append(str(body["messages"]))
        return {"summary": "Check the current schedule.", "facts": []}

    plans = [{"outcome": "Inspect TODAY_GATE_27", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plans, memory=True, memory_reply=extract) as (
        app,
        client,
        *_,
    ):
        epoch = await allow_dispatch(client)
        request = f"Start a new task in session {old['session_id']}: inspect TODAY_GATE_27."
        goal = await accepted(client, epoch, request, "fresh")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        async with asyncio.timeout(8):
            while True:
                pulse = app.state.connections.business.events_committed
                jobs = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"]
                job = next((j for j in jobs if j.get("run_id") == item["run_id"]), None)
                if job and job["status"] == "succeeded":
                    break
                await pulse.wait()
        assert prompts and any("TODAY_GATE_27" in p for p in prompts)
        assert all(marker not in p for p in prompts)


async def test_restart_discards_older_extraction_results_that_used_private_session_history(
    tmp_path, monkeypatch
):
    hold = asyncio.Event()
    started = asyncio.Event()

    async def park(service, lease):
        started.set()
        await hold.wait()

    async with dispatch_service(tmp_path, []) as (_, client, *_):
        workspace = await register(client, tmp_path / "review")
        prior = await ordinary(client, workspace, "PRIVATE_BANK_57")
        session = prior["session_id"]
        history = (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"]
        private = next(m for m in history if m["role"] == "user")
    plan = [{"outcome": "Inspect CURRENT_VOYAGE_86", "workspace_reference": None}]
    with monkeypatch.context() as stopped:
        stopped.setattr(MemoryExtractionService, "execute", park)
        async with dispatch_service(tmp_path, plan, memory=True) as (_, client, *_):
            epoch = await allow_dispatch(client)
            command = f"Start a new task in session {session}: inspect CURRENT_VOYAGE_86."
            goal = await accepted(client, epoch, command, "current")
            (item,) = await dispatched(client, goal, 1)
            await wait_status(client, item["run_id"], "succeeded")
            await asyncio.wait_for(started.wait(), 8)
    # A previous build could freeze a whole session and checkpoint already-generated facts.
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db, db:
        job, raw = db.execute(
            "SELECT id,payload_json FROM zeek_jobs WHERE kind='memory_extraction' AND run_id=?",
            (item["run_id"],),
        ).fetchone()
        payload = json.loads(raw)
        current = next(
            m["id"] for m in payload["messages"] if m["role"] == "user" and m["id"] != private["id"]
        )
        if all(m["id"] != private["id"] for m in payload["messages"]):
            payload["messages"].insert(0, private)
            payload["sources"].insert(
                0,
                dict(
                    id=private["id"],
                    version=private["version"],
                    digest=private["content_digest"],
                ),
            )
        payload.update(
            source_digest=content_digest(payload["sources"]),
            preparation_complete=True,
            prepared_result=[
                {
                    "summary": "Earlier job",
                    "facts": [
                        {
                            "content": "PRIVATE_BANK_57",
                            "source_ids": [current],
                            "category": "decision",
                            "scope": "workspace",
                            "confidence": 1.0,
                        }
                    ],
                }
            ],
        )
        db.execute("UPDATE zeek_jobs SET payload_json=? WHERE id=?", (json.dumps(payload), job))
    prompts = []

    def inspect(body):
        prompts.append(str(body["messages"]))
        return {"summary": "Current voyages only", "facts": []}

    async with dispatch_service(tmp_path, [], memory=True, memory_reply=inspect) as (
        app,
        client,
        *_,
    ):
        async with asyncio.timeout(8):
            while True:
                pulse = app.state.connections.business.events_committed
                result = (await client.get(f"/api/v1/jobs/{job}")).json()
                if result["status"] in {"succeeded", "failed"}:
                    break
                await pulse.wait()
        assert result["status"] == "succeeded" and not result["result"]["memory_ids"], result
        assert prompts and all(
            "CURRENT_VOYAGE_86" in p and "PRIVATE_BANK_57" not in p for p in prompts
        )
        assert not (await client.get("/api/v1/memories")).json()["items"]
    with closing(sqlite3.connect(tmp_path / "zeek.db")) as db:
        stored = db.execute("SELECT payload_json FROM zeek_jobs WHERE id=?", (job,)).fetchone()[0]
        assert "PRIVATE_BANK_57" not in stored
