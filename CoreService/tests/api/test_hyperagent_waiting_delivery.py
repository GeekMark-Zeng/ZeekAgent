"""Settled worker capacity and an outstanding workspace decision have different lifetimes."""

import asyncio
import json
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest

from tests.api.test_hyperagent_capacity import capacity
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.modules.storage.internal.persistence.transactions import Database


@dataclass
class WaitingTask:
    client: httpx.AsyncClient
    database: Database
    goal_url: str
    task_url: str
    epoch: str
    run_id: str
    generation: int
    continued: asyncio.Event
    finish: asyncio.Event
    export: Path

    async def control(self, action):
        result = await change(self.client, self.task_url, action, self.epoch, "control-extra")
        assert result.status_code == 202, result.text

    async def question(self):
        (item,) = (await self.client.get(f"/api/v1/runs/{self.run_id}/questions")).json()["items"]
        assert item["status"] == "pending"
        return item


async def assert_final(client, database, goal_url, verified):
    async with asyncio.timeout(10):
        while True:
            changed = database.events_committed
            detail = (await client.get(goal_url)).json()
            if detail["closure"] == "completed":
                break
            await changed.wait()
    notice = detail["completion"]
    assert (
        notice["outcome_count"] == verified
        and notice.get("unverified_optional_count", 0) == 2 - verified
    )
    history = (await client.get(goal_url + "/inputs")).json()["items"]
    assert [receipt for row in history for receipt in row.get("completions", [])] == [notice]
    url = goal_url + f"/deliveries/{notice['id']}/outcomes"
    cover = (await client.get(url)).json()["items"][1]
    assert cover["required"] is False
    assert (cover["state"], "reply" in cover) == (
        ("local_verified", True) if verified == 2 else ("optional_not_delivered", False)
    )


@asynccontextmanager
async def waiting_goal(
    tmp_path, *, approval=False, cover_report=True, hold_reply=False, stop_settlement=None
):
    names = ["Inspect the shipping note", "Check the printed cover"]
    spaces = [tmp_path / name / "project" for name in ("Shipping", "Cover")]
    original = [
        f'Inspect the dispatch note in "{spaces[0]}".',
        f'Optional: verify the cover in "{spaces[1]}".',
    ]
    can_ask, prove, continued, finish = (asyncio.Event() for _ in range(4))
    if not hold_reply:
        finish.set()
    export = tmp_path / "print-preview.txt"
    calls = Counter()

    async def respond(body):
        context = json.dumps(body["messages"])
        (owner,) = [i for i, name in enumerate(names) if name in context]
        calls[owner] += 1
        if owner == 1 and calls[owner] == 1:
            await can_ask.wait()
            if approval:
                return tool_stream([("write_file", {"path": str(export), "content": "Cover"})])
            return tool_stream([("ask_user", {"prompt": "Which print edition?"})])
        step = calls[owner] - owner
        if step == 1:
            if owner == 1:
                continued.set()
                await finish.wait()
                if not cover_report:
                    return chat_stream()
            await prove.wait()
            return tool_stream([("read_file", {"path": "note.txt"})])
        if step == 2:
            proof = submission(paths=["note.txt"])
            proof["report"]["acceptance_items"][0].update(
                requirement=original[owner], evidence_kind="inspection"
            )
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    def classify(body):
        intent = decision("question")
        # The classifier receives the recipient's original user excerpt, not the plan title.
        optional = any(
            "Optional: verify the cover in" in str(message["content"])
            for message in body["messages"]
            if message["role"] == "user"
        )
        intent["needs_verification"] = cover_report or not optional
        return intent

    plan = [
        dict(outcome=name, workspace_reference=str(path))
        for name, path in zip(names, spaces, strict=True)
    ]
    owners = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(original)
    ]
    service = tmp_path / "service"
    service.mkdir()
    async with dispatch_service(
        service,
        plan,
        source_assignments=owners,
        main_reply=respond,
        capacity=2,
        intent_reply=classify,
    ) as (app, client, *_):
        db = app.state.connections.business
        if stop_settlement is not None:

            async def leave_for_restart():
                return False

            stop_settlement.setattr(
                app.state.dispatcher.managed.journal, "settle_resumed_delivery", leave_for_restart
            )
        for space in spaces:
            await register(client, space, space.parent.name)
            (space / "note.txt").write_text(space.parent.name, encoding="utf-8")
        epoch = await allow_dispatch(client, window=2)
        created = await client.post(
            ROOT + "/objectives",
            headers=key("print-edition"),
            json={
                "database_epoch": epoch,
                "text": "\n".join(original),
                "execution_settings": {
                    "permission_level": "full" if approval else "workspace_readonly"
                },
            },
        )
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        path = f"{ROOT}/objectives/{goal}"
        try:
            by_name = {row["outcome"]: row for row in await dispatched(client, goal, 2)}
            cover = by_name[names[1]]
            run = cover["run_id"]
            if approval:
                # Dispatch creates a queued run. Claiming it advances the session ETag.
                # The tool call is still held by can_ask while we narrow the live policy.
                await wait_status(client, run, "running", database=db)
                session = "/api/v1/sessions/" + cover["session_id"]
                before = await client.get(session)
                assert before.json()["active_run_id"] == run
                tightened = await client.patch(
                    session,
                    headers={"If-Match": before.headers["etag"]},
                    json={"permission_level": "workspace_full"},
                )
                assert tightened.status_code == 200, tightened.text
            can_ask.set()
            wait = "waiting_approval" if approval else "waiting_input"
            checkpoint = await wait_status(client, run, wait, database=db)
            prove.set()
            await wait_status(client, by_name[names[0]]["run_id"], "succeeded", database=db)
            assert (await capacity(client))["available"] == 2
            detail = (await client.get(path)).json()
            assert detail["closure"] == "open" and not detail.get("completion")
            history = (await client.get(path + "/inputs")).json()["items"]
            assert not any(row.get("completions") for row in history)
            yield WaitingTask(
                client,
                db,
                path,
                f"{ROOT}/tasks/{cover['id']}",
                epoch,
                run,
                checkpoint["generation"],
                continued,
                finish,
                export,
            )
        finally:
            can_ask.set()
            prove.set()
            finish.set()


@pytest.mark.parametrize("cover_report", [True, False], ids=["verified-cover", "ordinary-answer"])
async def test_answering_the_original_question_closes_with_only_verified_workspace_outcomes(
    tmp_path, cover_report
):
    async with waiting_goal(tmp_path, cover_report=cover_report) as task:
        question = await task.question()
        response = await answer(task.client, task.run_id, question, "Autumn")
        assert response["question_id"] == question["id"]
        finished = await wait_status(task.client, task.run_id, "succeeded", database=task.database)
        assert finished["generation"] == task.generation
        if not cover_report:
            assert (
                next(p["intent"] for p in finished["phases"] if p["phase"] == "intent")[
                    "needs_verification"
                ]
                is False
            )
        await assert_final(task.client, task.database, task.goal_url, 1 + int(cover_report))


async def test_stopping_at_the_original_approval_settles_the_goal_without_performing_the_write(
    tmp_path,
):
    async with waiting_goal(tmp_path, approval=True) as task:
        review = (
            await task.client.get("/api/v1/approvals", params={"run_id": task.run_id})
        ).json()["items"]
        assert len(review) == 1 and review[0]["status"] == "pending"
        assert not task.export.exists()
        await task.control("stop")
        await wait_status(task.client, task.run_id, "cancelled", database=task.database)
        await assert_final(task.client, task.database, task.goal_url, 1)
        assert not task.export.exists()


async def test_detach_survives_restart_and_keeps_the_question_in_the_original_session(
    tmp_path, monkeypatch
):
    async with waiting_goal(tmp_path, stop_settlement=monkeypatch) as task:
        question = await task.question()
        await task.control("detach")
        assert (await task.client.get(task.goal_url)).json()["closure"] == "open"
    async with dispatch_service(tmp_path / "service", []) as (app, client, *_, calls):
        await assert_final(client, app.state.connections.business, task.goal_url, 1)
        saved = (await client.get(f"/api/v1/runs/{task.run_id}/questions")).json()["items"]
        assert [(row["id"], row["status"]) for row in saved] == [(question["id"], "pending")]
        assert (await client.get(f"/api/v1/runs/{task.run_id}")).json()["status"] == "waiting_input"
        assert not calls


async def test_detaching_a_running_optional_task_waits_for_its_original_execution_to_settle(
    tmp_path,
):
    async with waiting_goal(tmp_path, hold_reply=True) as task:
        await answer(task.client, task.run_id, await task.question(), "Autumn")
        await asyncio.wait_for(task.continued.wait(), 8)
        await task.control("detach")
        assert (await task.client.get(task.goal_url)).json()["closure"] == "open"
        task.finish.set()
        await wait_status(task.client, task.run_id, "succeeded", database=task.database)
        await assert_final(task.client, task.database, task.goal_url, 1)
