"""A running native execution accepts a coordination mandate at its own safe boundary."""

import asyncio
import json
from pathlib import Path

from tests.api.test_hyperagent_adoptions import candidates
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_targets import edit, placements
from tests.api.test_hyperagent_task_controls import change
from tests.api.test_memory_extraction import extraction_job
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_native_approvals import decide
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.storage.api.run_repository import read_input_boundary


async def start_private(client, workspace, text):
    reply = await client.post(
        "/api/v1/sessions",
        headers=key("native"),
        json={
            "workspace_id": workspace["id"],
            "execution_mode": "trusted_local",
            "permission_level": "workspace_full",
            "input": {"content_blocks": [{"type": "text", "text": text}]},
        },
    )
    assert reply.status_code == 201, reply.text
    return reply.json()["run"]["run_id"]


async def choose_live(client, goal, epoch, workspace, run_id, status):
    (target,) = (await placements(client, goal))["items"]
    options = await candidates(client, workspace)
    assert [s["run_id"] for s in options] == [run_id]
    source = options[0]
    assert source["run_status"] == status
    response = await client.post(
        f"{ROOT}/objectives/{goal}/adoptions",
        headers=edit("adopt-live", target),
        json={
            "database_epoch": epoch,
            "resolution_id": target["id"],
            "run_id": run_id,
            "source_version": source["source_version"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["work_item_id"]


async def test_queued_selection_uses_native_claim_and_keeps_the_ceiling_after_detach(
    tmp_path, monkeypatch
):
    prompt = "Review the final balance."
    plan = [{"outcome": prompt, "workspace_reference": None}]
    entered, release = asyncio.Event(), asyncio.Event()
    managed_calls = []

    async def reply(body):
        if prompt in str(body["messages"]) and body.get("tools"):
            managed_calls.append(body)
            if len(managed_calls) == 1:
                entered.set()
                await release.wait()
                return tool_stream(
                    [("write_file", {"path": "unapproved.txt", "content": "New balance"})]
                )
        return chat_stream()

    async with dispatch_service(tmp_path, plan, capacity=1, main_reply=reply) as (app, client, *_):
        project = tmp_path / "ledger"
        workspace = await register(client, project)
        note = project / "ledger.txt"
        note.write_text("Original balance", encoding="utf-8")
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, prompt, "goal")
        await wait_plan(client, goal, "proposed")

        async def park(*args, **kwargs):
            return None

        try:
            with monkeypatch.context() as parked:
                parked.setattr(app.state.runs, "claim", park)
                run = await start_private(client, workspace, "Inspect entries.")
                item = await choose_live(client, goal, epoch, workspace["id"], run, "queued")
                pending = (await client.get(f"/api/v1/runs/{run}")).json()
                assert pending["status"] == "queued" and not pending.get("execution_limit")
            app.state.dispatcher.notify()
            await asyncio.wait_for(entered.wait(), 8)
            path = f"{ROOT}/tasks/{item}"
            attached = (await client.get(path)).json()
            assert attached["run_id"] == run and attached["run_permission"] == "workspace_readonly"
            released = await change(client, path, "detach", epoch, "detach")
            assert released.status_code == 202, released.text
        finally:
            release.set()
        final = await wait_status(client, run, "succeeded")
        assert final["execution_limit"]["permission_level"] == "workspace_readonly"
        assert final["execution_limit"]["permission_epoch"] >= 1
        assert any("Writing is prohibited" in str(call["messages"]) for call in managed_calls[1:])
        session = (await client.get(f"/api/v1/sessions/{final['session_id']}")).json()
        copy = (await client.get(f"/api/v1/working-copies/{session['working_copy_id']}")).json()
        assert not (Path(copy["root_path"]) / "unapproved.txt").exists()
        assert not (project / "unapproved.txt").exists()
        assert note.read_text(encoding="utf-8") == "Original balance"
        assert (await client.get(path)).json()["state"] == "detached"


async def test_a_running_task_receives_the_mandate_on_the_same_run_at_full_capacity(tmp_path):
    private_text, instruction = (
        "Read the open ledger.",
        "Verify the final balance for the coordinator.",
    )
    plan = [{"outcome": instruction, "workspace_reference": None}]
    entered, release = asyncio.Event(), asyncio.Event()

    async def reply(body):
        if instruction in str(body["messages"]) and private_text in str(body["messages"]):
            return chat_stream().replace("Hello", "The managed balance is 82.")
        if not entered.is_set() and "Classify" not in str(body) and private_text in str(body):
            entered.set()
            await release.wait()
        return chat_stream()

    async with dispatch_service(tmp_path, plan, capacity=1, main_reply=reply) as (app, client, *_):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, instruction, "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, private_text)
        try:
            await asyncio.wait_for(entered.wait(), 8)
            original = await wait_status(client, run_id, "running")
            item_id = await choose_live(client, goal, epoch, workspace["id"], run_id, "running")
            async with app.state.connections.business.engine.connect() as connection:
                owner = await read_input_boundary(connection, run_id)
                nested = await read_input_boundary(connection, run_id, include_adoption=False)
            assert owner.pending == "adoption" and nested.pending is None
        finally:
            release.set()
        final = await wait_status(client, run_id, "succeeded")
        item = (await client.get(f"{ROOT}/tasks/{item_id}")).json()
        assert (item["session_id"], item["development_id"], item["run_id"]) == (
            original["session_id"],
            original["development_id"],
            run_id,
        )
        assert final["config_digest"] == original["config_digest"]
        assert final["generation"] > original["generation"]
        assert final["execution_limit"]["work_item_id"] == item_id
        assert final["execution_limit"]["permission_level"] == "workspace_readonly"
        instructions = (await client.get(f"{ROOT}/tasks/{item_id}/instructions")).json()["items"]
        assert [(r["turn_id"], r["text"]) for r in instructions] == [
            (final["turn_id"], instruction)
        ]
        delivery = item["execution"]["delivery"]
        messages = (await client.get(f"/api/v1/sessions/{original['session_id']}/messages")).json()[
            "items"
        ]
        delivered = next(m for m in messages if m["id"] == delivery["message_id"])
        assert (
            delivered["role"] == "assistant"
            and delivered["content_blocks"][0]["text"] == "The managed balance is 82."
        )
        sessions = (await client.get("/api/v1/sessions")).json()["items"]
        rows = (await client.get(f"/api/v1/sessions/{original['session_id']}/runs")).json()["items"]
        assert len(sessions) == 1 and [r["id"] for r in rows] == [run_id]


async def test_selected_waiting_task_keeps_its_question_until_answered_after_restart(tmp_path):
    goal_text = "Reconcile the final ledger."
    plan = [{"outcome": goal_text, "workspace_reference": None}]
    asked = False

    async def reply(body):
        nonlocal asked
        if not asked and any(t["function"]["name"] == "ask_user" for t in body.get("tools", [])):
            asked = True
            return tool_stream(
                [("ask_user", {"prompt": "Which month do the private entries cover?"})]
            )
        return chat_stream()

    async with dispatch_service(tmp_path, plan, main_reply=reply) as (_, client, *_):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, goal_text, "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, "Review the private entries.")
        run = await wait_status(client, run_id, "waiting_input")
        item = await choose_live(client, goal, epoch, workspace["id"], run_id, "waiting_input")
        (question,) = (await client.get(f"/api/v1/runs/{run_id}/questions")).json()["items"]
        pending = (await client.get(f"/api/v1/runs/{run_id}")).json()
        assert (pending["generation"], pending["checkpoint_ref"]) == (
            run["generation"],
            run["checkpoint_ref"],
        )
        assert pending["status"] == "waiting_input" and "execution_limit" not in pending
        assert (await client.get(f"{ROOT}/tasks/{item}/instructions")).json()["items"] == []

    async with dispatch_service(tmp_path, plan, main_reply=reply) as (_, client, *_):
        still_waiting = (await client.get(f"/api/v1/runs/{run_id}")).json()
        assert (
            still_waiting["status"] == "waiting_input"
            and still_waiting["pending_hyper_adoption"] == item
        )
        await answer(client, run_id, question, "November")
        final = await wait_status(client, run_id, "succeeded")
        assert final["execution_limit"]["work_item_id"] == item
        assert final["generation"] == run["generation"] + 1
        assert len((await client.get(f"{ROOT}/tasks/{item}/instructions")).json()["items"]) == 1


async def test_task_that_finishes_before_authorized_handover_requires_new_selection(tmp_path):
    prompt = "Reconcile monthly totals."
    plan = [{"outcome": prompt, "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        _,
        client,
        release,
        invoked,
        _,
    ):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, prompt, "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, "Read existing notes.")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            await wait_status(client, run_id, "running")
            item = await choose_live(client, goal, epoch, workspace["id"], run_id, "running")
            settings = await client.get(ROOT)
            disabled = await client.patch(
                ROOT,
                headers={**key("disable"), "If-Match": settings.headers["etag"]},
                json={"database_epoch": epoch, "dispatch_enabled": False},
            )
            assert disabled.status_code == 200
        finally:
            release.set()
        result = await wait_status(client, run_id, "succeeded")
        assert "execution_limit" not in result and "pending_hyper_adoption" not in result
        detail = (await client.get(f"{ROOT}/tasks/{item}")).json()
        assert (detail["state"], detail["dispatch_reason"]) == (
            "dispatch_blocked",
            "adoption_source_finished",
        )
        (settled,) = await candidates(client, workspace["id"])
        (target,) = (await placements(client, goal))["items"]
        accepted_again = await client.post(
            f"{ROOT}/objectives/{goal}/adoptions",
            headers=edit("select-completed", target),
            json={
                "database_epoch": epoch,
                "resolution_id": target["id"],
                "run_id": run_id,
                "source_version": settled["source_version"],
            },
        )
        assert accepted_again.status_code == 200 and accepted_again.json()["basis"] == "native_task"


async def test_resuming_a_replaced_selection_cannot_block_the_new_owner(tmp_path):
    prompt = "Review ledger totals."
    plan = [{"outcome": prompt, "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        _,
        client,
        release,
        invoked,
        _,
    ):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        first = await accepted(client, epoch, prompt, "first")
        second = await accepted(client, epoch, prompt, "second")
        await wait_plan(client, first, "proposed")
        await wait_plan(client, second, "proposed")
        run = await start_private(client, workspace, "Read the ledger.")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            await wait_status(client, run, "running")
            old = await choose_live(client, first, epoch, workspace["id"], run, "running")
            old_path = f"{ROOT}/tasks/{old}"
            assert (await change(client, old_path, "stop", epoch, "stop")).status_code == 202
            new = await choose_live(client, second, epoch, workspace["id"], run, "running")
            assert (await change(client, old_path, "resume", epoch, "resume")).status_code == 202
        finally:
            release.set()
        final = await wait_status(client, run, "succeeded")
        assert final["execution_limit"]["work_item_id"] == new
        old_item = (await client.get(old_path)).json()
        assert (
            old_item["state"] == "dispatch_blocked"
            and old_item["dispatch_reason"] == "adoption_source_changed"
        )
        assert (await client.get(old_path + "/instructions")).json()["items"] == []


async def test_failed_instruction_delivery_preserves_the_original_private_run(
    tmp_path, monkeypatch
):
    plan = [{"outcome": "Inspect totals", "workspace_reference": None}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        app,
        client,
        release,
        invoked,
        _,
    ):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Inspect totals.", "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, "Read the ledger.")
        original = app.state.runs.history.record_message

        async def unavailable(tx, session, role, blocks, **kwargs):
            if role == "coordinator":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "Instruction could not be recorded.", 409
                )
            return await original(tx, session, role, blocks, **kwargs)

        monkeypatch.setattr(app.state.runs.history, "record_message", unavailable)
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            initial = await wait_status(client, run_id, "running")
            item = await choose_live(client, goal, epoch, workspace["id"], run_id, "running")
        finally:
            release.set()
        final = await wait_status(client, run_id, "succeeded")
        assert final["generation"] == initial["generation"] and "execution_limit" not in final
        assert (await client.get(f"{ROOT}/tasks/{item}")).json()["state"] == "dispatch_blocked"
        assert (await client.get(f"{ROOT}/tasks/{item}/instructions")).json()["items"] == []


async def test_pending_native_approval_is_resolved_before_handover(tmp_path):
    data, outside = tmp_path / "data", tmp_path / "outside.txt"
    data.mkdir()
    plan = [{"outcome": "Review the ledger", "workspace_reference": None}]
    proposed = False

    async def reply(body):
        nonlocal proposed
        if not proposed and any(
            t["function"]["name"] == "write_file" for t in body.get("tools", [])
        ):
            proposed = True
            return tool_stream(
                [("write_file", {"path": str(outside), "content": "Original proposal"})]
            )
        return chat_stream()

    async with dispatch_service(data, plan, main_reply=reply) as (_, client, *_):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Review the ledger.", "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, "Prepare a reviewed note.")
        private = await wait_status(client, run_id, "waiting_approval")
        path = "/api/v1/approvals"
        (approval,) = (await client.get(path, params={"run_id": run_id})).json()["items"]
        item = await choose_live(client, goal, epoch, workspace["id"], run_id, "waiting_approval")
        assert (await client.get(path, params={"run_id": run_id})).json()["items"] == [approval]
        assert (
            not outside.exists()
            and (await client.get(f"{ROOT}/tasks/{item}/instructions")).json()["items"] == []
        )
        decision = await decide(client, approval, "reject")
        assert decision.status_code == 200, decision.text
        final = await wait_status(client, run_id, "succeeded")
        assert final["execution_limit"]["work_item_id"] == item and not outside.exists()
        assert final["generation"] == private["generation"] + 1


async def test_extraction_after_live_handover_requires_user_authored_preference_evidence(tmp_path):
    plan = [{"outcome": "Reconcile balances", "workspace_reference": None}]

    def suggest(body):
        prompt = next(
            m["content"] for m in body["messages"] if "Conversation data:\n" in m["content"]
        )
        ids = json.loads(prompt.split("Conversation data:\n", 1)[1])["allowed_source_ids"]
        return {
            "summary": "A suggested preference",
            "facts": [
                {
                    "content": "Always use my format",
                    "category": "preference",
                    "scope": "user",
                    "confidence": 1,
                    "source_ids": [ids[-1]],
                }
            ],
        }

    async with dispatch_service(
        tmp_path, plan, hold_execution=True, memory=True, memory_reply=suggest
    ) as (_, client, release, invoked, _):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Reconcile balances.", "goal")
        await wait_plan(client, goal, "proposed")
        run_id = await start_private(client, workspace, "Read the ledger.")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            await wait_status(client, run_id, "running")
            item = await choose_live(client, goal, epoch, workspace["id"], run_id, "running")
        finally:
            release.set()
        finished = await wait_status(client, run_id, "succeeded")
        assert finished["execution_limit"]["work_item_id"] == item
        job = await extraction_job(client, {"succeeded", "failed"})
        assert job["status"] == "failed"
        assert (await client.get("/api/v1/memories")).json()["items"] == []


async def test_only_allocated_user_words_reach_the_native_scope_classifier_on_handover(tmp_path):
    original, instruction = "Only edit ledger.txt.", "Reconcile ledger totals"
    plan = [{"outcome": instruction, "workspace_reference": None}]
    assigned = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    async with dispatch_service(
        tmp_path, plan, source_assignments=assigned, hold_execution=True
    ) as (
        _,
        client,
        release,
        invoked,
        seen,
    ):
        workspace = await register(client, tmp_path / "ledger")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "goal")
        await wait_plan(client, goal, "proposed")
        run = await start_private(client, workspace, "Review the current ledger.")
        try:
            await asyncio.wait_for(invoked.wait(), 8)
            await wait_status(client, run, "running")
            item = await choose_live(client, goal, epoch, workspace["id"], run, "running")
        finally:
            release.set()
        assert (await wait_status(client, run, "succeeded"))["execution_limit"][
            "work_item_id"
        ] == item
        marker = "Pending trusted USER inputs, in order:\n"
        scopes = [
            m["content"].split(marker, 1)[1]
            for request in seen
            for m in json.loads(request)
            if isinstance(m.get("content"), str) and marker in m["content"]
        ]
        assert any(original in words for words in scopes)
        assert all(instruction not in words for words in scopes)
