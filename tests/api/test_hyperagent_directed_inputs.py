"""Addressed objective messages reach existing work in its native session."""

import asyncio
import json

import pytest
from sqlalchemy import update

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    control,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key
from tests.api.test_hyperagent_receiver_instructions import dispatched, records_reviewer
from tests.api.test_hyperagent_task_controls import change
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.adapters.storage.api.run_access import read_run_model_routes
from zeekagent.adapters.storage.api.task_scope_admission import TaskScopeDenied, file_admission
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import mandates


async def send(client, objective, epoch, text, request_id):
    result = await client.post(
        f"{ROOT}/objectives/{objective}/inputs",
        json={"text": text, "database_epoch": epoch},
        headers=key(request_id),
    )
    assert result.status_code == 202, result.text
    return result.json()


async def native_inputs(client, run):
    response = await client.get(f"/api/v1/runs/{run}/inputs")
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def source_record(client, objective, receipt):
    response = await client.get(f"{ROOT}/objectives/{objective}/inputs")
    assert response.status_code == 200, response.text
    return next(row for row in response.json()["items"] if row["id"] == receipt["input_id"])


async def test_pending_work_item_input_precedes_independent_review_admission(tmp_path):
    path = tmp_path / "ledger"
    original = f'For "{path}": inspect the ledger report.'
    proposal = {"outcome": "Inspect ledger", "workspace_reference": str(path)}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    reviews = []

    async def respond(body):
        if schema_name(body) == "VerificationReport":
            reviews.append(str(body["messages"]))
            blocked = report("blocked")
            blocked.update(summary="The ledger report is missing.", dependency_paths=[])
            return json_stream(blocked)
        return chat_stream()

    async with dispatch_service(
        tmp_path, [proposal], source_assignments=[claim], hold_execution=True, main_reply=respond
    ) as (app, client, release, invoked, _):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "start")
        (task,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(invoked.wait(), 10)
        note = f'For "{path}": also check the ledger total LEDGER_483.'
        receipt = await send(client, goal, epoch, note, "follow")
        (queued,) = (await source_record(client, goal, receipt))["deliveries"]
        assert queued["state"] == "pending" and queued["work_item_id"] == task["id"]
        release.set()
        result = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        (applied,) = await native_inputs(client, task["run_id"])
        assert applied["status"] == "applied"
        last = next(p for p in reversed(result["phases"]) if p["phase"] == "verify")
        assert last["details"]["verification_policy"]["admissions_used"] == 1
        assert len(reviews) == 1 and "LEDGER_483" in reviews[0]
        assert last["details"]["reports"]["acceptance"]["report"]["status"] == "blocked"
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"


async def test_addressed_followup_reaches_only_its_running_work_item_once(tmp_path):
    paths = [tmp_path / name / "project" for name in ("ledger", "shipping")]
    originals = [f'For "{path}": inspect the {path.parent.name} report.' for path in paths]
    proposals = [
        {"outcome": f"Inspect {path.parent.name}", "workspace_reference": str(path)}
        for path in paths
    ]
    claims = [
        {"input_revision": 1, "quote": text, "owner_index": i, "participant_indices": [i]}
        for i, text in enumerate(originals)
    ]
    async with dispatch_service(
        tmp_path, proposals, source_assignments=claims, hold_execution=True
    ) as (app, client, release, invoked, calls):
        for path in paths:
            await register(client, path)
        epoch = await allow_dispatch(client)
        objective = await accepted(client, epoch, "\n".join(originals), "start")
        rows = await dispatched(client, objective, 2)
        target, sibling = sorted(rows, key=lambda row: row["outcome"])
        await wait_status(client, target["run_id"], "running")
        await asyncio.wait_for(invoked.wait(), 10)
        note = f'For "{paths[0]}": also check the ledger total LEDGER_483.'
        receipt = await send(client, objective, epoch, note, "follow")
        assert await send(client, objective, epoch, note, "follow") == receipt
        (queued,) = (await source_record(client, objective, receipt))["deliveries"]
        assert (queued["work_item_id"], queued["state"]) == (target["id"], "pending")
        assert not await native_inputs(client, sibling["run_id"])
        release.set()
        await wait_status(client, target["run_id"], "succeeded")
        (applied,) = await native_inputs(client, target["run_id"])
        assert applied["status"] == "applied" and applied["kind"] == "steer"
        assert applied["input"]["content_blocks"][0]["text"] == note
        messages = (await client.get(f"/api/v1/sessions/{target['session_id']}/messages")).json()[
            "items"
        ]
        (original,) = [
            m for m in messages if any(b.get("text") == note for b in m["content_blocks"])
        ]
        assert original["role"] == "user" and receipt["input_id"] in original["source_ids"]
        assert {row["id"] for row in await task_rows(client, objective)} == {
            target["id"],
            sibling["id"],
        }
        assert len([call for call in calls if "Propose the outcomes" in call]) == 1
        (received,) = (await source_record(client, objective, receipt))["deliveries"]
        assert received["state"] == "delivered" and received["session_id"] == target["session_id"]
        assert all("LEDGER_483" not in call for call in calls if "Inspect shipping" in call)
        assert any("LEDGER_483" in call for call in calls)
        db = app.state.connections.business
        async with db.transaction() as tx:
            await tx.connection.execute(
                update(mandates)
                .where(mandates.c.issuer_ref == receipt["input_id"])
                .values(status="review_required")
            )
        async with db.engine.connect() as conn:
            assert not await read_run_model_routes(conn, target["session_id"], target["run_id"])
            assert await read_run_model_routes(conn, sibling["session_id"], sibling["run_id"])


@pytest.mark.parametrize("pause", [False, True], ids=["finished", "held-until-resume"])
async def test_addressed_request_after_completion_continues_the_same_development(tmp_path, pause):
    path = tmp_path / "billing"
    initial = f'For "{path}": inspect the billing total.'
    async with dispatch_service(
        tmp_path, [{"outcome": "Inspect the billing total", "workspace_reference": str(path)}]
    ) as (_, client, _, _, calls):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, initial, "initial")
        (before,) = await dispatched(client, goal, 1)
        await wait_status(client, before["run_id"], "succeeded")
        if pause:
            await control(client, goal, epoch, "pause")
        note = f'For "{path}": also check the invoice date.'
        receipt = await send(client, goal, epoch, note, "new-request")
        if pause:
            (held,) = (await source_record(client, goal, receipt))["deliveries"]
            assert held["state"] == "held"
            assert (await client.get(f"{ROOT}/tasks/{before['id']}")).json()["run_id"] == before[
                "run_id"
            ]
            await control(client, goal, epoch, "resume")
        async with asyncio.timeout(10):
            while True:
                after = (await client.get(f"{ROOT}/tasks/{before['id']}")).json()
                if after["run_id"] != before["run_id"]:
                    break
                await asyncio.sleep(0.03)
        await wait_status(client, after["run_id"], "succeeded")
        assert (after["session_id"], after["development_id"]) == (
            before["session_id"],
            before["development_id"],
        )
        assert await send(client, goal, epoch, note, "new-request") == receipt
        history = (await client.get(f"/api/v1/sessions/{after['session_id']}/messages")).json()[
            "items"
        ]
        new = [
            m
            for m in history
            if m["role"] == "user" and any(b.get("text") == note for b in m["content_blocks"])
        ]
        assert len(new) == 1 and receipt["input_id"] in new[0]["source_ids"]
        assert new[0]["turn_id"] != next(
            m["turn_id"] for m in history if m["role"] == "user" and m not in new
        )
        assert len([call for call in calls if "Propose the outcomes" in call]) == 1
        goal_info = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        assert goal_info["input_revision"] == receipt["input_revision"] == 2
        assert goal_info["planning"]["input_revision"] == 1


@pytest.mark.parametrize("natural", [False, True], ids=["addressed", "ordinary-language"])
async def test_named_recipient_lines_are_separate_even_when_sent_as_one_message(tmp_path, natural):
    paths = [tmp_path / name / "project" for name in ("billing", "shipping")]
    names = ["Billing", "\u7269\u6d41"]
    initial = [f'For "{path}": inspect records.txt.' for path in paths]
    markers = ["INVOICES_256", "PARCELS_701"]
    lines = ["For Billing: count INVOICES_256.", "\u7ed9\u7269\u6d41\uff1acheck PARCELS_701."]
    if natural:
        lines = [
            "Please ask Billing to count INVOICES_256.",
            "\u8bf7\u8ba9\u7269\u6d41\u6838\u5bf9 PARCELS_701\u3002",
        ]

    async with dispatch_service(
        tmp_path,
        [{"workspace_reference": str(path), "outcome": path.parent.name} for path in paths],
        source_assignments=[
            {"input_revision": 1, "quote": line, "owner_index": n, "participant_indices": [n]}
            for n, line in enumerate(initial)
        ],
        hold_execution=True,
        main_reply=records_reviewer(
            {marker: (initial[n], lines[n]) for n, marker in enumerate(markers)}
        ),
    ) as (app, client, release, _, calls):
        for name, path, marker in zip(names, paths, markers, strict=True):
            await register(client, path, name)
            (path / "records.txt").write_text(marker + "\n", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(initial), "start")
        items = sorted(await dispatched(client, goal, 2), key=lambda r: r["outcome"])
        receipt = await send(client, goal, epoch, "\n".join(lines), "two-additions")
        assert {
            r["work_item_id"] for r in (await source_record(client, goal, receipt))["deliveries"]
        } == {r["id"] for r in items}
        release.set()
        for n, item in enumerate(items):
            await wait_status(
                client, item["run_id"], "succeeded", database=app.state.connections.business
            )
            (delivered,) = await native_inputs(client, item["run_id"])
            assert [b["text"] for b in delivered["input"]["content_blocks"]] == [lines[n]]
            timeline = await client.get(
                f"{ROOT}/tasks/{item['id']}/instructions",
                params={"objective_id": goal, "include_replies": True},
            )
            assert timeline.json()["items"][0]["source_excerpt"] == lines[n]
            assert markers[1 - n] not in timeline.text
            run = await app.state.runs.get(item["run_id"])
            review = RunDeliveryContext(app.state.connections.business, run)
            _, criteria = await review.outcomes(check_name="acceptance")
            assert [c.partition("\n")[2] for c in criteria if c.startswith("criterion:")] == [
                initial[n],
                lines[n],
            ]
        assert all("PARCELS_701" not in call or "INVOICES_256" not in call for call in calls)


async def test_two_work_items_in_one_workspace_require_an_unambiguous_address(tmp_path):
    path = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [
            {"outcome": outcome, "workspace_reference": str(path)}
            for outcome in ("Count", "Compare")
        ],
        hold_execution=True,
    ) as (_, client, release, _, _):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Count and compare in "{path}".', "start")
        first, second = await dispatched(client, goal, 2)
        result = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("ambiguous"),
            json={"database_epoch": epoch, "text": f'For "{path}": inspect the total.'},
        )
        assert (
            result.status_code == 409
            and result.json()["error"]["details"]["reason"] == "ambiguous_work_item"
        )
        note = f'For "{second["id"]}": also inspect rounding.'
        source = await send(client, goal, epoch, note, "specific")
        assert source["input_revision"] == 2
        release.set()
        await wait_status(client, second["run_id"], "succeeded")
        assert not await native_inputs(client, first["run_id"])
        assert len(await native_inputs(client, second["run_id"])) == 1


async def test_followup_cannot_answer_a_native_question_and_detach_cancels_its_delivery(tmp_path):
    path = tmp_path / "ledger"
    called = False

    async def ask(_):
        nonlocal called
        if called:
            return chat_stream()
        called = True
        return tool_stream([("ask_user", {"prompt": "Which period should I inspect?"})])

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect the ledger", "workspace_reference": str(path)}],
        main_reply=ask,
    ) as (_, client, _, _, _):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{path}".', "start")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "waiting_input")
        note = f'For "{path}": confirm the September figures.'
        receipt = await send(client, goal, epoch, note, "waiting")
        (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
        assert delivery["reason"] == "waiting_input"
        path = "/api/v1/runs/" + item["run_id"]
        (question,) = (await client.get(path + "/questions")).json()["items"]
        assert question["status"] == "pending" and not await native_inputs(client, item["run_id"])
        detached = await change(client, f"{ROOT}/tasks/{item['id']}", "detach", epoch, "detach")
        assert detached.status_code == 202, detached.text
        (cancelled,) = (await source_record(client, goal, receipt))["deliveries"]
        assert (cancelled["state"], cancelled["reason"]) == ("cancelled", "work_item_detach")
        assert (await client.get(path)).json()["status"] == "waiting_input"


async def test_followup_inherits_the_existing_work_items_file_permission(tmp_path):
    path = tmp_path / "billing"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Review billing", "workspace_reference": str(path)}],
        hold_execution=True,
    ) as (app, client, release, invoked, _):
        await register(client, path)
        epoch = await allow_dispatch(client)
        source = await client.post(
            ROOT + "/objectives",
            headers=key("original"),
            json={
                "database_epoch": epoch,
                "text": f'Inspect "{path}".',
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert source.status_code == 202, source.text
        goal = source.json()["objective_id"]
        (item,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(invoked.wait(), 8)
        receipt = await send(
            client, goal, epoch, f'For "{path}": also check refunded payments.', "additional"
        )
        current = await app.state.runs.get(item["run_id"])
        with pytest.raises(TaskScopeDenied):
            async with file_admission(
                app.state.connections.business, current, path, [("ledger.txt", "write", False)]
            ):
                pytest.fail(
                    "A new file effect was admitted before the pending user input was resolved."
                )
        release.set()
        run = await wait_status(client, item["run_id"], "succeeded")
        assert run["execution_limit"]["permission_level"] == "workspace_full"
        (routed,) = (await source_record(client, goal, receipt))["deliveries"]
        assert routed["state"] == "delivered"


async def test_replanning_after_a_directed_input_cites_the_real_revision(tmp_path):
    path = tmp_path / "ledger"
    original = f'Inspect "{path}".'
    private = f'For "{path}": count PRIVATE_RECORD_092.'
    revised = "Put the final public summary in chronological order."
    proposal = {"outcome": "Inspect the ledger", "workspace_reference": str(path)}

    def planner(content):
        if revised not in content:
            return None
        prompt = next(m["content"] for m in json.loads(content) if "User messages:" in m["content"])
        messages = json.loads(prompt.split("User messages:\n", 1)[1])
        revision = (
            messages[-1]["input_revision"] if isinstance(messages[-1], dict) else len(messages)
        )
        return {
            "summary": "Update the public summary",
            "proposals": [proposal],
            "dependencies": [],
            "source_assignments": [
                {
                    "input_revision": revision,
                    "quote": revised,
                    "owner_index": 0,
                    "participant_indices": [0],
                }
            ],
        }

    async with dispatch_service(tmp_path, [proposal], planning_reply=planner) as (
        _,
        client,
        _,
        _,
        calls,
    ):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "first")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        await send(client, goal, epoch, private, "addressed")
        latest = await send(client, goal, epoch, revised, "replan")
        assert latest["input_revision"] == 3
        async with asyncio.timeout(10):
            while True:
                info = (await client.get(f"{ROOT}/objectives/{goal}")).json()["planning"]
                if info["status"] in {"blocked", "proposed"}:
                    break
                await asyncio.sleep(0.03)
        assert info["status"] == "proposed", info["reason"]
        assert info["plan"]["source_assignments"][0]["input_revision"] == 3
        assert all("PRIVATE_RECORD_092" not in c for c in calls if "Propose the outcomes" in c)


async def test_restart_preserves_an_undelivered_input_and_its_idempotency_key(tmp_path):
    path = tmp_path / "billing"
    proposals = [
        {"outcome": "Review the invoices in records.txt", "workspace_reference": str(path)}
    ]
    initial = f'For "{path}": inspect records.txt.'
    note = f'For "{path}": also count the overdue invoices in records.txt.'
    async with dispatch_service(
        tmp_path, proposals, main_reply=records_reviewer({"INV-8": (initial,)})
    ) as (_, client, _, _, _):
        await register(client, path)
        (path / "records.txt").write_text("INV-8 overdue\n", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, initial, "start")
        (original,) = await dispatched(client, goal, 1)
        await wait_status(client, original["run_id"], "succeeded")
        await control(client, goal, epoch, "pause")
        receipt = await send(client, goal, epoch, note, "follow")
    async with dispatch_service(
        tmp_path, proposals, main_reply=records_reviewer({"INV-8": (note,)})
    ) as (restarted, client, _, _, calls):
        assert await send(client, goal, epoch, note, "follow") == receipt
        (held,) = (await source_record(client, goal, receipt))["deliveries"]
        assert held["state"] == "held" and not calls
        await control(client, goal, epoch, "resume")
        async with asyncio.timeout(10):
            while True:
                committed = restarted.state.connections.business.events_committed
                if (await source_record(client, goal, receipt))["deliveries"][0][
                    "state"
                ] == "delivered":
                    break
                await committed.wait()
        current = (await client.get(f"{ROOT}/tasks/{original['id']}")).json()
        await wait_status(client, current["run_id"], "succeeded")
        assert (
            current["development_id"] == original["development_id"]
            and current["run_id"] != original["run_id"]
        )
        page = (await client.get(f"{ROOT}/tasks/{original['id']}/instructions")).json()["items"]
        assert [row["source_input_id"] for row in page].count(receipt["input_id"]) == 1
        assert {row["input_revision"] for row in page} == {1, 2}
        transcript = (
            await client.get(f"/api/v1/sessions/{original['session_id']}/messages")
        ).json()["items"]
        for instruction in page:
            base = f"{ROOT}/sessions/{original['session_id']}/instructions"
            path = f"{base}/{instruction['message_id']}/source"
            params = {
                "message_version": instruction["message_version"],
                "message_digest": instruction["message_digest"],
            }
            origin = await client.get(path, params=params)
            assert origin.status_code == 200, origin.text
            assert origin.json() == {
                "objective_id": goal,
                "input_id": instruction["source_input_id"],
                "input_revision": instruction["input_revision"],
                "database_epoch": epoch,
            }
            assert (
                await client.get(path, params={**params, "message_version": 91})
            ).status_code == 404
            wrong = path.replace(original["session_id"], "another-session")
            assert (await client.get(wrong, params=params)).status_code == 404
            stale = {**params, "message_digest": "sha256:" + "0" * 64}
            assert (await client.get(path, params=stale)).status_code == 404
            excerpt = next(
                msg
                for msg in transcript
                if msg["role"] == "user" and instruction["source_input_id"] in msg["source_ids"]
            )
            excerpt_url = f"{base}/{excerpt['id']}/source"
            excerpt_version = {
                "message_version": excerpt["version"],
                "message_digest": excerpt["content_digest"],
            }
            forwarded = await client.get(excerpt_url, params=excerpt_version)
            assert forwarded.status_code == 200, forwarded.text
            assert forwarded.json() == origin.json()
            foreign = excerpt_url.replace(original["session_id"], "another-session")
            assert (await client.get(foreign, params=excerpt_version)).status_code == 404
            assert (await client.get(excerpt_url, params=stale)).status_code == 404


async def test_instruction_history_pairs_each_dispatch_with_its_own_reply(tmp_path):
    path = tmp_path / "billing"
    outcome = "Inspect the billing total"
    async with dispatch_service(
        tmp_path, [{"outcome": outcome, "workspace_reference": str(path)}], hold_execution=True
    ) as (app, client, release, _, calls):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'For "{path}": inspect the billing total.', "start")
        (task,) = await dispatched(client, goal, 1)
        task_url = f"{ROOT}/tasks/{task['id']}"
        instructions = task_url + "/instructions"
        options = {"objective_id": goal, "limit": 1, "include_replies": True}
        (pending,) = (await client.get(instructions, params=options)).json()["items"]
        assert "reply" not in pending
        release.set()
        first = await wait_status(client, task["run_id"], "succeeded")
        await send(client, goal, epoch, f'For "{path}": also check the invoice date.', "followup")
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                current = (await client.get(task_url)).json()
                if current["run_id"] != first["id"]:
                    break
                await committed.wait()
        second = await wait_status(client, current["run_id"], "succeeded")
        before = len(calls)
        page = (await client.get(instructions, params=options)).json()
        for run in (second, first):
            (receipt,) = page["items"]
            assert receipt["turn_id"] == run["turn_id"]
            delivery = next(
                phase["details"]["delivery"]
                for phase in reversed(run["phases"])
                if phase["phase"] == "response" and phase["status"] == "completed"
            )
            reply = receipt["reply"]
            assert (
                reply["run_id"],
                reply["generation"],
                reply["message_id"],
                reply["excerpt"],
            ) == (run["id"], run["generation"], delivery["final_message_id"], "Hello")
            message = (await client.get(f"/api/v1/messages/{reply['message_id']}")).json()
            assert (reply["message_version"], reply["message_digest"], message["turn_id"]) == (
                message["version"],
                message["content_digest"],
                receipt["turn_id"],
            )
            if run == second:
                assert "also check the invoice date." in receipt.get("source_excerpt", "")
                assert "inspect the billing total" not in receipt["source_excerpt"]
                assert page["next_cursor"]
                page = (
                    await client.get(
                        instructions, params={**options, "cursor": page["next_cursor"]}
                    )
                ).json()
        assert page["next_cursor"] is None
        assert all(
            "reply" not in row and "source_excerpt" not in row
            for row in (await client.get(instructions)).json()["items"]
        )
        assert len(calls) == before


async def test_a_native_turn_winning_admission_receives_the_queued_followup_once(
    tmp_path, monkeypatch
):
    path = tmp_path / "billing"
    arrived, proceed = asyncio.Event(), asyncio.Event()
    proposals = [{"outcome": "Review invoices", "workspace_reference": str(path)}]
    async with dispatch_service(tmp_path, proposals) as (app, client, _, _, _):
        await register(client, path)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{path}".', "start")
        (original,) = await dispatched(client, goal, 1)
        await wait_status(client, original["run_id"], "succeeded")
        create_turn = app.state.runs.create_turn

        async def hold_preparation(*args, **kwargs):
            admission = kwargs.get("admission")
            if admission and admission.directed_input:
                arrived.set()
                await proceed.wait()
            return await create_turn(*args, **kwargs)

        monkeypatch.setattr(app.state.runs, "create_turn", hold_preparation)
        receipt = await send(client, goal, epoch, f'For "{path}": check adjustments.', "followup")
        try:
            await asyncio.wait_for(arrived.wait(), 8)
            response = await client.post(
                f"/api/v1/sessions/{original['session_id']}/turns",
                headers=key("workspace-user"),
                json={
                    "development_action": "continue",
                    "development_id": original["development_id"],
                    "input": {
                        "content_blocks": [{"type": "text", "text": "Continue the invoice review."}]
                    },
                },
            )
            assert response.status_code == 202, response.text
            native = response.json()["run_id"]
            await wait_status(client, native, "succeeded")
        finally:
            proceed.set()
        (steer,) = await native_inputs(client, native)
        assert steer["status"] == "applied"
        tasks = (await client.get(f"{ROOT}/tasks/{original['id']}/instructions")).json()["items"]
        assert [r["source_input_id"] for r in tasks].count(receipt["input_id"]) == 1
        turns = (await client.get(f"/api/v1/sessions/{original['session_id']}/turns")).json()[
            "items"
        ]
        assert len(turns) == 2
        history_url = f"/api/v1/sessions/{original['session_id']}/messages"
        (human,) = [
            message
            for message in (await client.get(history_url)).json()["items"]
            if message["role"] == "user"
            and any(
                block.get("text") == "Continue the invoice review."
                for block in message["content_blocks"]
            )
        ]
        origin_url = f"{ROOT}/sessions/{original['session_id']}/instructions/{human['id']}/source"
        assert (
            await client.get(
                origin_url,
                params={
                    "message_version": human["version"],
                    "message_digest": human["content_digest"],
                },
            )
        ).status_code == 404
