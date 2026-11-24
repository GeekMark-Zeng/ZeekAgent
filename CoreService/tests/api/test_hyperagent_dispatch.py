"""A selected workspace receives a host-bound first turn with a durable execution limit."""

import asyncio
import json
from contextlib import asynccontextmanager
from inspect import isawaitable

import httpx2
import pytest
from sqlalchemy import func, select, update

from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_hyperagent_planning import accepted, document, wait_plan, write
from tests.api.test_hyperagent_targets import register
from tests.api.test_memory_extraction import extraction_job
from tests.api.test_run_execution import wait_status as wait_run_status
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.api.continuation_tables import run_continuations
from zeekagent.modules.storage.api.conversation_tables import sessions
from zeekagent.modules.storage.api.run_tables import runs
from zeekagent.modules.storage.api.working_copy_tables import working_copies
from zeekagent.modules.storage.internal.persistence.development_tables import developments
from zeekagent.modules.storage.internal.persistence.hyperagent import dispatch
from zeekagent.modules.storage.internal.persistence.hyperagent.dispatch_candidates import (
    ready_candidate,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    work_items,
)


def restrict_original_dispatch(monkeypatch, condition):
    """Control which native effects occur in the source database of a restore fixture."""

    async def select_item(connection, *, recovering):
        return await connection.scalar(
            select(work_items.c.id)
            .where(condition, ready_candidate(recovering=recovering))
            .order_by(work_items.c.ready_since, work_items.c.id)
            .limit(1)
        )

    monkeypatch.setattr(dispatch, "next_dispatch", select_item)


@asynccontextmanager
async def dispatch_service(
    tmp_path,
    proposals,
    *,
    capacity=5,
    dependencies=(),
    source_assignments=None,
    hold_execution=False,
    main_reply=None,
    memory=False,
    memory_reply=None,
    browser_host_secret=None,
    port=8765,
    planning_reply=None,
    config=None,
    embedding_reply=None,
    verification_requested=False,
    intent_reply=None,
    activate_on_first_start=True,
):
    config = document() if config is None else config
    if memory:
        config["settings"].setdefault("memory", {})["automatic_extraction"] = True
    if main_reply is not None:
        config["providers"]["first"]["definition"]["model_profiles"][0].update(
            tool_calling=True, structured_output=True
        )
    write(tmp_path, config)
    release, invoked = asyncio.Event(), asyncio.Event()
    seen = []

    async def respond(request):
        body = json.loads(request.content)
        if embedding_reply and request.url.path.endswith("/embeddings"):
            return embedding_reply(body)
        content = json.dumps(body.get("messages", []))
        seen.append(content)
        if "Propose the outcomes" in content:
            plan = planning_reply(content) if planning_reply else None
            if isawaitable(plan):
                plan = await plan
            data = json_stream(
                plan
                or {
                    "summary": "Assign local work",
                    "proposals": proposals,
                    "dependencies": list(dependencies),
                    **(
                        {"source_assignments": source_assignments}
                        if source_assignments is not None
                        else {}
                    ),
                }
            )
        elif "Classify the user's current goal" in content:
            intent = intent_reply(body) if intent_reply else decision("question")
            if verification_requested:
                intent["needs_verification"] = True
            if "Also interpret explicit task action constraints" not in content:
                intent.pop("task_constraint")
            data = json_stream(with_steering(body, intent))
        elif "Summarize this conversation and extract durable preferences" in content:
            data = json_stream(
                memory_reply(body)
                if memory_reply
                else {"summary": "No lasting preferences.", "facts": []}
            )
        else:
            invoked.set()
            if hold_execution:
                await release.wait()
            data = await main_reply(body) if main_reply else chat_stream()
        if isinstance(data, httpx2.Response):
            return data
        return httpx2.Response(
            200, content=data.encode(), headers={"content-type": "text/event-stream"}
        )

    first_start = not (tmp_path / "zeek.db").exists()
    app = create_app(
        AppSettings(data_dir=tmp_path, port=port, limits={"concurrent_runs": capacity}),
        model_transport=httpx2.MockTransport(respond),
        browser_host_secret=browser_host_secret,
    )
    async with app.router.lifespan_context(app), open_local(app) as client:
        try:
            if first_start and activate_on_first_start:
                await enable_coordination(client)
            yield app, client, release, invoked, seen
        finally:
            release.set()


async def allow_dispatch(client, window=5):
    state = await client.get(ROOT)
    epoch = state.json()["database_epoch"]
    reply = await client.patch(
        ROOT,
        json={
            "database_epoch": epoch,
            "enabled": True,
            "dispatch_enabled": True,
            "max_active_work_items": window,
        },
        headers={**key("allow"), "If-Match": state.headers["etag"]},
    )
    assert reply.status_code == 200, reply.text
    assert reply.json()["dispatch_enabled"] and reply.json()["max_active_work_items"] == window
    return epoch


async def task_rows(client, goal):
    response = await client.get(ROOT + "/tasks", params={"objective_id": goal})
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def wait_task(app, client, goal, state):
    async with asyncio.timeout(8):
        while True:
            changed = app.state.connections.business.events_committed
            for item in await task_rows(client, goal):
                if item["state"] == state:
                    return item
            await changed.wait()


async def wait_status(client, run_id, status, *, database=None):
    async with asyncio.timeout(10):
        while True:
            changed = database.events_committed if database is not None else None
            actual = (await client.get(f"/api/v1/runs/{run_id}")).json()
            if actual["status"] == status:
                return actual
            if actual["status"] in {"succeeded", "failed", "cancelled", "recovery_required"}:
                pytest.fail(
                    f"Expected {status}, received {actual['status']}: {actual.get('reason')}"
                )
            if changed is None:
                await asyncio.sleep(0.03)
            else:
                await changed.wait()


async def control(client, goal, epoch, action):
    path = f"{ROOT}/objectives/{goal}"
    latest = await client.get(path)
    answer = await client.post(
        path + "/" + action,
        json={"database_epoch": epoch},
        headers={**key(action), "If-Match": latest.headers["etag"]},
    )
    assert answer.status_code == 202, answer.text


async def test_dispatch_binds_first_run_before_claim_and_preserves_original_user_authority(
    tmp_path,
):
    directory = tmp_path / "ledger"
    assigned = "Count the ledger entries and summarize the result."
    original = f'Inspect "{directory}".'
    async with dispatch_service(
        tmp_path,
        [{"outcome": assigned, "workspace_reference": str(directory)}],
        hold_execution=True,
    ) as (app, client, release, invoked, calls):
        workspace = await register(client, directory)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "start")
        await asyncio.wait_for(invoked.wait(), 10)
        (task,) = await task_rows(client, goal)
        detail = (await client.get(f"{ROOT}/tasks/{task['id']}")).json()
        run = (await client.get(f"/api/v1/runs/{detail['run_id']}")).json()
        assert (
            detail["workspace_id"] == workspace["id"] and detail["session_id"] == run["session_id"]
        )
        assert detail["development_id"] == run["development_id"] and run["status"] == "running"
        assert run["execution_limit"]["work_item_id"] == task["id"]
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        messages = (await client.get(f"/api/v1/sessions/{run['session_id']}/messages")).json()[
            "items"
        ]
        assert [m["content_blocks"][0]["text"] for m in messages if m["role"] == "user"] == [
            original
        ]
        (instruction,) = [m for m in messages if m["role"] == "coordinator"]
        assert instruction["content_blocks"][0]["text"] == assigned
        assert detail["source_input_id"] in instruction["source_ids"]
        assert assigned in calls[-1]
        classifications = [call for call in calls if "Classify the user's current goal" in call]
        assert classifications and all(assigned not in call for call in classifications)
        await accepted(client, epoch, original, "start")
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 1
        release.set()
        await wait_status(client, run["id"], "succeeded")


async def test_stop_during_workspace_preparation_leaves_no_project_resources(tmp_path, monkeypatch):
    directory = tmp_path / "slow"
    staged, proceed = asyncio.Event(), asyncio.Event()
    async with dispatch_service(
        tmp_path, [{"outcome": "Count entries", "workspace_reference": str(directory)}]
    ) as (app, client, *unused):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        original = app.state.session_starts.prepare_first

        async def pause_before_admission(request):
            value = await original(request)
            staged.set()
            await proceed.wait()
            return value

        monkeypatch.setattr(app.state.session_starts, "prepare_first", pause_before_admission)
        goal = await accepted(client, epoch, f'Review "{directory}".', "run")
        try:
            await asyncio.wait_for(staged.wait(), 8)
            placements = await client.get(f"{ROOT}/objectives/{goal}/target-resolutions")
            (registered,) = placements.json()["items"]
            assert registered["state"] == "registered" and not registered.get(
                "instruction_received"
            )
            ready = await client.get(
                ROOT + "/tasks", params={"objective_id": goal, "activity": "ready"}
            )
            assert ready.status_code == 200 and ready.json()["items"] == []
            (preparing,) = await task_rows(client, goal)
            assert preparing["activity"] == "preparing_workspace" and preparing["state"] == "ready"
            priority = await client.patch(
                f"{ROOT}/tasks/{preparing['id']}/priority",
                headers={**key("leased"), "If-Match": f'"{preparing["version"]}"'},
                json={"objective_id": goal, "database_epoch": epoch, "priority": "urgent"},
            )
            assert priority.status_code == 409 and (
                priority.json()["error"]["details"]["reason"] == "work_item_not_queued"
            )
            await control(client, goal, epoch, "stop")
        finally:
            proceed.set()
        await asyncio.wait_for(asyncio.shield(app.state.dispatcher.managed.preparing), 3)
        (item,) = await task_rows(client, goal)
        assert item["state"] == "stopped"
        async with app.state.connections.business.engine.connect() as connection:
            for table in (sessions, developments, runs, working_copies, assignments):
                assert await connection.scalar(select(func.count()).select_from(table)) == 0


async def test_stop_after_admission_cancels_the_bound_run_before_another_task_starts(tmp_path):
    directory = tmp_path / "queue"
    proposals = [
        {"outcome": f"Count batch {i}", "workspace_reference": str(directory)} for i in range(4)
    ]
    async with dispatch_service(tmp_path, proposals, hold_execution=True) as (
        app,
        client,
        release,
        invoked,
        _,
    ):
        await register(client, directory)
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, f'Inspect "{directory}".', "inspect")
        await asyncio.wait_for(invoked.wait(), 10)
        rows = await task_rows(client, goal)
        assert sorted(item["state"] for item in rows) == ["dispatched", "ready", "ready", "ready"]
        async with app.state.connections.business.engine.connect() as connection:
            run_id = (await connection.execute(select(runs.c.id))).scalar_one()
        await control(client, goal, epoch, "stop")
        await wait_status(client, run_id, "cancelled")
        assert all(item["state"] == "stopped" for item in await task_rows(client, goal))
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(assignments)) == 1


async def test_enabling_dispatch_does_not_retroactively_grant_old_sources(tmp_path):
    directory = tmp_path / "old-plan"
    proposals = [{"outcome": "Count entries", "workspace_reference": str(directory)}]
    async with dispatch_service(tmp_path, proposals, hold_execution=True) as (
        app,
        client,
        *_,
    ):
        await register(client, directory)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, f'Inspect "{directory}".', "plan-only")
        await wait_plan(client, goal, "proposed")
        assert await allow_dispatch(client) == epoch
        assert await app.state.dispatcher.managed.journal.reserve(5) is None
        (item,) = await task_rows(client, goal)
        assert item["state"] == "ready"
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert detail["dispatch_reason"] == "source_dispatch_not_authorized"
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 0
        for index in range(5):
            ordinary = await client.post(
                "/api/v1/sessions",
                headers=key(f"ordinary-{index}"),
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "input": {"content_blocks": [{"type": "text", "text": "Review this message."}]},
                },
            )
            assert ordinary.status_code == 201, ordinary.text
            await wait_status(client, ordinary.json()["run"]["run_id"], "running")
        assert (await client.get(ROOT)).json()["capacity"]["available"] == 0
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert (
            detail["activity"] == "ready"
            and detail["dispatch_reason"] == "source_dispatch_not_authorized"
        )


async def test_foreground_runs_and_managed_reservations_share_the_worker_window(tmp_path):
    from tests.api.test_hyperagent_directed_inputs import send, source_record

    directory = tmp_path / "capacity"
    proposals = [
        {"outcome": f"Review item {i}", "workspace_reference": str(directory)} for i in range(5)
    ]
    async with dispatch_service(tmp_path, proposals, capacity=3, hold_execution=True) as (
        app,
        client,
        release,
        *_,
    ):
        await register(client, directory)
        ordinary = []
        for index in range(2):
            response = await client.post(
                "/api/v1/sessions",
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "input": {"content_blocks": [{"type": "text", "text": "Read my message."}]},
                },
                headers=key(f"ordinary-{index}"),
            )
            assert response.status_code == 201, response.text
            ordinary.append(response.json()["run"]["run_id"])
        for run in ordinary:
            await wait_status(client, run, "running")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Review "{directory}".', "capacity")
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        await wait_status(client, detail["run_id"], "running")
        assert (await client.get(ROOT)).json()["capacity"] == {
            "service_limit": 3,
            "managed_limit": 3,
            "foreground_active": 2,
            "managed_executing": 1,
            "managed_reserved": 0,
            "available": 0,
        }
        assert (
            sum(row["activity"] == "waiting_capacity" for row in await task_rows(client, goal)) == 4
        )
        async with occupied_writer(app), asyncio.timeout(2):
            assert await app.state.dispatcher.managed.journal.reserve(3) is None
        asked = await send(client, goal, epoch, "How is it going?", "shared-progress")
        report = await source_record(client, goal, asked)
        assert report["inquiry"]["snapshot"]["activities"] == {"running": 1, "waiting_capacity": 4}
        progress_url = f"{ROOT}/objectives/{goal}/progress"
        summary = await client.get(progress_url)
        assert summary.status_code == 200, summary.text
        assert summary.json()["activities"] == report["inquiry"]["snapshot"]["activities"]
        assert summary.json()["captured_at"] and summary.json()["plan_revision"] == 1
        assert (await client.get(f"{ROOT}/objectives/missing/progress")).status_code == 404
        waiting = await accepted(
            client, epoch, f'Check the other releases in "{directory}".', "other-goal"
        )
        await wait_plan(client, waiting, "proposed")
        ready = await client.get(
            ROOT + "/tasks", params={"objective_id": waiting, "activity": "ready"}
        )
        assert ready.status_code == 200 and ready.json()["items"] == []
        waiting_items = await task_rows(client, waiting)
        assert len(waiting_items) == 5 and all(
            row["activity"] == "waiting_capacity" for row in waiting_items
        )
        await control(client, waiting, epoch, "stop")
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 3
            assert await connection.scalar(select(func.count()).select_from(working_copies)) == 1
        await control(client, goal, epoch, "stop")
        release.set()


async def test_receiver_route_is_checked_before_source_text_enters_a_workspace(tmp_path):
    directory = tmp_path / "route"
    async with dispatch_service(
        tmp_path, [{"outcome": "Review totals", "workspace_reference": str(directory)}]
    ) as (app, client, *_):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        reply = await client.post(
            ROOT + "/objectives",
            headers=key("restricted"),
            json={
                "database_epoch": epoch,
                "text": f'Review "{directory}".',
                "execution_settings": {"model_ref": "second/test-model"},
            },
        )
        assert reply.status_code == 202
        objective = reply.json()["objective_id"]
        blocked = await wait_task(app, client, objective, "dispatch_blocked")
        item = (await client.get(f"{ROOT}/tasks/{blocked['id']}")).json()
        assert item["dispatch_reason"] == "required_source_route_denied"
        assert item["session_id"] is None and item["run_id"] is None
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 0


async def test_checkpoint_rechecks_routes_of_earlier_inputs_before_sending_again(tmp_path):
    directory = tmp_path / "ledger"
    proposals = [{"outcome": "Review the ledger", "workspace_reference": None}]
    receiver_calls = 0

    async def respond(body):
        nonlocal receiver_calls
        receiver_calls += 1
        if receiver_calls == 1:
            return tool_stream([("ask_user", {"prompt": "Which ledger period?"})])
        return chat_stream()

    async with dispatch_service(tmp_path, proposals, main_reply=respond) as (app, client, *_):
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "Review the ledger totals.", "start")
        await wait_plan(client, goal, "proposed")
        await register(client, directory)
        proposals[0]["workspace_reference"] = str(directory)
        appended = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            json={"database_epoch": epoch, "text": f'Use the ledger in "{directory}".'},
            headers=key("choose-workspace"),
        )
        assert appended.status_code == 202
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        run = await wait_status(client, detail["run_id"], "waiting_input")
        question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
        async with app.state.connections.business.transaction() as tx:
            original = await tx.connection.scalar(
                select(inputs.c.id).where(
                    inputs.c.objective_id == goal, inputs.c.input_revision == 1
                )
            )
            assert original and original != detail["source_input_id"]
            changed = await tx.connection.execute(
                update(mandates)
                .where(mandates.c.issuer_ref == original)
                .values(allowed_model_routes={})
            )
            assert changed.rowcount == 1
        await answer(client, run["id"], question, "November")
        result = await wait_run_status(
            client, run["id"], {"succeeded", "failed", "paused", "recovery_required"}
        )
        assert receiver_calls == 1
        assert (
            result["status"] == "failed"
            and result["reason"] == "The source does not authorize this receiver model route."
        )


async def test_coordinator_instructions_are_excluded_from_automatic_memory_sources(tmp_path):
    directory = tmp_path / "ledger"
    instruction = "Use the temporary ledger layout in this assignment."
    proposals = [{"outcome": instruction, "workspace_reference": str(directory)}]
    async with dispatch_service(tmp_path, proposals, memory=True) as (app, client, _, __, calls):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client, epoch, f'Inspect the original ledger in "{directory}".', "memory"
        )
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        await wait_status(client, detail["run_id"], "succeeded")
        await extraction_job(client, {"succeeded"})
        requests = [call for call in calls if "extract durable preferences" in call]
        assert requests and all(
            "Inspect the original ledger" in call and instruction not in call for call in requests
        )


@pytest.mark.parametrize("source", ["assistant", "user"])
async def test_managed_user_preferences_require_an_authentic_user_source(tmp_path, source):
    directory = tmp_path / "notes"
    proposals = [{"outcome": "Inspect the notes.", "workspace_reference": str(directory)}]

    def suggest(body):
        prompt = next(
            item["content"]
            for item in body["messages"]
            if "Conversation data:\n" in item["content"]
        )
        sources = json.loads(prompt.split("Conversation data:\n", 1)[1])["allowed_source_ids"]
        return {
            "summary": "A proposed preference",
            "facts": [
                {
                    "content": "Always use this layout",
                    "category": "preference",
                    "scope": "user",
                    "confidence": 1,
                    "source_ids": [sources[0 if source == "user" else -1]],
                }
            ],
        }

    async with dispatch_service(tmp_path, proposals, memory=True, memory_reply=suggest) as (
        app,
        client,
        *_,
    ):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        goal = await accepted(
            client, epoch, f'I prefer this layout. Inspect "{directory}".', "notes"
        )
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        await wait_status(client, detail["run_id"], "succeeded")
        job = await extraction_job(client, {"succeeded", "failed"})
        memories = await client.get("/api/v1/memories")
        assert memories.status_code == 200
        if source == "assistant":
            assert job["status"] == "failed"
            assert memories.json()["items"] == []
        else:
            assert job["status"] == "succeeded"
            (memory,) = memories.json()["items"]
            assert memory["content"] == "Always use this layout"


async def test_final_message_failure_rolls_back_the_native_assignment_and_copy(
    tmp_path, monkeypatch
):
    directory = tmp_path / "atomic"
    proposals = [{"outcome": "Inspect totals", "workspace_reference": str(directory)}]
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        write_message = app.state.runs.history.record_message

        async def fail_coordinator(tx, session, role, blocks, **options):
            if role == "coordinator":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The receipt could not be recorded.", 409
                )
            return await write_message(tx, session, role, blocks, **options)

        monkeypatch.setattr(app.state.runs.history, "record_message", fail_coordinator)
        goal = await accepted(client, epoch, f'Review "{directory}".', "atomic")
        row = await wait_task(app, client, goal, "dispatch_blocked")
        detail = (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
        assert detail["session_id"] is None and detail["run_id"] is None
        async with app.state.connections.business.engine.connect() as connection:
            for table in (sessions, developments, runs, working_copies, assignments):
                assert await connection.scalar(select(func.count()).select_from(table)) == 0


async def test_native_assignment_and_source_identity_survive_service_restart(tmp_path):
    directory = tmp_path / "restart"
    proposals = [{"outcome": "Inspect ledger", "workspace_reference": str(directory)}]
    source = f'Review "{directory}".'
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        objective = await accepted(client, epoch, source, "request")
        item = await wait_task(app, client, objective, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        bound = (await client.get(path)).json()
        await wait_status(client, bound["run_id"], "succeeded")
        before = (await client.get(path)).json()
        assert before["activity"] == "execution_finished"
        assert before["run_id"] == bound["run_id"] and before["execution"]["delivery"]
    async with dispatch_service(tmp_path, proposals) as (app, client, _, invoked, calls):
        assert (await client.get(ROOT)).json()["dispatch_enabled"]
        assert await accepted(client, epoch, source, "request") == objective
        assert (await client.get(path)).json() == before
        assert await app.state.dispatcher.managed.journal.reserve(5) is None
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(assignments)) == 1
        assert not invoked.is_set() and not calls


async def test_answered_checkpoint_waits_for_a_new_managed_seat_and_reuses_its_run(tmp_path):
    first, second = tmp_path / "one" / "question", tmp_path / "two" / "other"
    proposals = [{"outcome": "Ask for a ledger period.", "workspace_reference": str(first)}]
    asked, occupied, release, resumed = (asyncio.Event() for _ in range(4))

    async def respond(body):
        content = json.dumps(body.get("messages", []))
        if "Hold the second ledger." in content:
            occupied.set()
            await release.wait()
        elif "Ask for a ledger period." in content:
            if not asked.is_set():
                asked.set()
                return tool_stream([("ask_user", {"prompt": "Which ledger period?"})])
            resumed.set()
        return chat_stream()

    async with dispatch_service(tmp_path, proposals, main_reply=respond) as (app, client, *_):
        await register(client, first)
        await register(client, second)
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, f'Review "{first}".', "first-ledger")
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        run = await wait_status(client, detail["run_id"], "waiting_input")
        (question,) = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
        assert question["prompt"] == "Which ledger period?"
        proposals[:] = [{"outcome": "Hold the second ledger.", "workspace_reference": str(second)}]
        other = await accepted(client, epoch, f'Inspect "{second}".', "second-ledger")
        try:
            await asyncio.wait_for(occupied.wait(), 8)
            receipt = await answer(client, run["id"], question, "November")
            assert receipt["question_id"] == question["id"]
            assert (await client.get(f"{ROOT}/tasks/{item['id']}")).json()[
                "activity"
            ] == "resume_waiting_capacity"
            async with app.state.connections.business.engine.connect() as connection:
                assert (
                    await connection.scalar(
                        select(run_continuations.c.status).where(
                            run_continuations.c.run_id == run["id"]
                        )
                    )
                    == "queued"
                )
            assert await app.state.runs.claim("additional-worker") is None
            assert not resumed.is_set()
        finally:
            release.set()
        finished = await wait_status(client, run["id"], "succeeded")
        assert resumed.is_set()
        assert (finished["thread_id"], finished["generation"]) == (
            run["thread_id"],
            run["generation"],
        )
        other_item = await wait_task(app, client, other, "dispatched")
        assert other_item["id"] != item["id"]
        async with app.state.connections.business.engine.connect() as connection:
            assert await connection.scalar(select(func.count()).select_from(runs)) == 2
