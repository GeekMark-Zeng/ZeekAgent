"""Objective follow-ups address the user's actual native execution or published result."""

import asyncio

import pytest
from sqlalchemy import delete

from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record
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
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.modules.storage.internal.persistence.tables import idempotency


async def test_native_session_and_run_reach_the_right_work_in_a_shared_workspace(tmp_path):
    root = tmp_path / "ledger"
    plans = [{"outcome": title, "workspace_reference": str(root)} for title in ("Debit", "Credit")]
    async with dispatch_service(tmp_path, plans, hold_execution=True) as (
        _,
        client,
        release,
        _,
        calls,
    ):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check debits and credits in "{root}".', "ledger")
        first, second = await dispatched(client, goal, 2)
        lines = [
            f"\u7ee7\u7eed\u4f1a\u8bdd {first['session_id']}\uff0c\u6838\u5bf9 DEBIT_47\u3002"
            "\u540c\u65f6\u68c0\u67e5\u5c0f\u6570\u4f4d\u3002",
            f"Continue run `{second['run_id']}`: also inspect CREDIT_56.",
        ]
        receipt = await send(client, goal, epoch, "\n".join(lines), "both")
        result = await source_record(client, goal, receipt)
        assert {r["work_item_id"] for r in result["deliveries"]} == {first["id"], second["id"]}
        release.set()
        for work, note in zip((first, second), lines, strict=True):
            await wait_status(client, work["run_id"], "succeeded")
            (applied,) = await native_inputs(client, work["run_id"])
            assert applied["input"]["content_blocks"][0]["text"] == note
        assert sum("Propose the outcomes" in body for body in calls) == 1


@pytest.mark.parametrize("source", ["development", "report", "delivery"])
async def test_exact_history_reference_continues_its_original_development(tmp_path, source):
    root = tmp_path / "ledger"
    published = False

    async def respond(_):
        nonlocal published
        if not published:
            published = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": "Totals verified."})]
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check totals", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, _, _, calls):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check the totals in "{root}".', "ledger")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        if source == "report":
            (report,) = (await client.get(f"{ROOT}/tasks/{item['id']}/reports")).json()["items"]
            identity = report["id"]
        elif source == "delivery":
            task = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
            identity = task["execution"]["delivery"]["message_id"]
        else:
            identity = item["development_id"]
        note = f"Continue {identity}: also verify the invoice date."
        receipt = await send(client, goal, epoch, note, "follow")
        assert await send(client, goal, epoch, note, "follow") == receipt
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
                if delivery["state"] == "delivered":
                    break
                await committed.wait()
        (after,) = await task_rows(client, goal)
        current = (await client.get(f"{ROOT}/tasks/{after['id']}")).json()
        assert (current["id"], current["session_id"], current["development_id"]) == (
            item["id"],
            item["session_id"],
            item["development_id"],
        )
        assert current["run_id"] != item["run_id"]
        await wait_status(client, current["run_id"], "succeeded")
        assert sum("Propose the outcomes" in body for body in calls) == 1


async def test_a_followup_for_another_objectives_session_does_not_replace_the_plan(tmp_path):
    root = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check totals", "workspace_reference": str(root)}],
        hold_execution=True,
    ) as (_, client, release, _, _):
        await register(client, root)
        epoch = await allow_dispatch(client)
        one, other = [
            await accepted(client, epoch, f'Check "{root}".', key) for key in ("first", "other")
        ]
        (foreign,) = await dispatched(client, other, 1)
        (own,) = await dispatched(client, one, 1)
        reply = await client.post(
            f"{ROOT}/objectives/{one}/inputs",
            headers=key("foreign"),
            json={"database_epoch": epoch, "text": f"For {foreign['session_id']}: check invoices."},
        )
        assert reply.status_code == 409, reply.text
        assert reply.json()["error"]["details"]["reason"] == "execution_reference_unavailable"
        mixed = await client.post(
            ROOT + "/objectives",
            headers=key("two-goals"),
            json={
                "database_epoch": epoch,
                "text": f"For {own['id']}: review dates.\nFor {foreign['run_id']}: review totals.",
            },
        )
        assert mixed.status_code == 409
        assert mixed.json()["error"]["details"]["reason"] == "ambiguous_execution_objective"
        assert {o["id"] for o in (await client.get(ROOT + "/objectives")).json()["items"]} == {
            one,
            other,
        }
        assert (await client.get(f"{ROOT}/objectives/{one}")).json()["input_revision"] == 1
        assert not await native_inputs(client, foreign["run_id"])
        assert not await native_inputs(client, own["run_id"])
        release.set()


@pytest.mark.parametrize("quoted", ["fenced", "blockquote"])
async def test_a_quoted_execution_reference_does_not_redirect_a_new_objective(tmp_path, quoted):
    root = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"outcome": "Review examples", "workspace_reference": str(root)}]
    ) as (_, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        original = await accepted(client, epoch, f'Review "{root}".', "original")
        (item,) = await dispatched(client, original, 1)
        await wait_status(client, item["run_id"], "succeeded")
        command = f"Continue run {item['run_id']}: check the invoice."
        example = f"```text\n{command}\n```" if quoted == "fenced" else f"> Example. {command}"
        text = f'In "{root}", document this example command:\n{example}'
        another = await accepted(client, epoch, text, "document")
        assert another != original
        assert not await native_inputs(client, item["run_id"])


async def test_session_with_two_native_developments_requires_a_specific_task(tmp_path):
    root = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path, [{"outcome": "Check totals", "workspace_reference": str(root)}]
    ) as (_, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check "{root}".', "ledger")
        (item,) = await dispatched(client, goal, 1)
        await wait_status(client, item["run_id"], "succeeded")
        private = await client.post(
            f"/api/v1/sessions/{item['session_id']}/turns",
            headers=key("private"),
            json={
                "input": {
                    "content_blocks": [{"type": "text", "text": "Inspect the archive separately."}]
                },
                "development_action": "new",
            },
        )
        assert private.status_code == 202, private.text
        separate = await wait_status(client, private.json()["run_id"], "succeeded")
        assert separate["development_id"] != item["development_id"]
        reply = await client.post(
            f"{ROOT}/objectives/{goal}/inputs",
            headers=key("session"),
            json={
                "database_epoch": epoch,
                "text": f"Continue session {item['session_id']}: review totals.",
            },
        )
        assert (
            reply.status_code == 409
            and reply.json()["error"]["details"]["reason"] == "ambiguous_session_task"
        )
        assert not await native_inputs(client, separate["id"])


async def test_a_followup_for_a_queued_work_item_waits_for_its_first_assignment(tmp_path):
    root = tmp_path / "ledger"
    plans = [{"outcome": name, "workspace_reference": str(root)} for name in ("Debit", "Credit")]
    async with dispatch_service(tmp_path, plans, capacity=1, hold_execution=True) as (
        app,
        client,
        release,
        _,
        calls,
    ):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check debit and credit in "{root}".', "ledger")
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                initial = await task_rows(client, goal)
                queued = [row for row in initial if row["state"] == "ready"]
                if len(initial) == 2 and len(queued) == 1:
                    break
                await committed.wait()
        item = queued[0]["id"]
        note = f"For {item}: verify the tax date as well."
        receipt = await send(client, goal, epoch, note, "queued")
        (pending,) = (await source_record(client, goal, receipt))["deliveries"]
        assert (pending["work_item_id"], pending["state"], pending["reason"]) == (
            item,
            "pending",
            "awaiting_assignment",
        )
        release.set()
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                (pending,) = (await source_record(client, goal, receipt))["deliveries"]
                if pending["state"] == "delivered":
                    break
                await committed.wait()
        assert {row["id"] for row in await task_rows(client, goal)} == {
            row["id"] for row in initial
        }
        assert sum("Propose the outcomes" in body for body in calls) == 1


async def test_global_continuation_returns_to_the_owner_and_replays_after_the_source_is_detached(
    tmp_path,
):
    root = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check totals", "workspace_reference": str(root)}],
        hold_execution=True,
    ) as (app, client, release, _, calls):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check totals in "{root}".', "ledger")
        (item,) = await dispatched(client, goal, 1)
        path = ROOT + "/objectives"
        body = {"database_epoch": epoch, "text": f"Continue {item['run_id']}: recheck the total."}
        chat = (await client.get(f"{path}/{goal}")).json()["conversation_id"]
        for query in [{"new_conversation": True}, {"conversation_id": chat}]:
            separate = await client.post(path, params=query, headers=key("separate"), json=body)
            assert separate.status_code == 409
        assert len((await client.get(f"{path}/{goal}/inputs")).json()["items"]) == 1
        results = await asyncio.gather(
            *(client.post(path, headers=key("from-home"), json=body) for _ in range(2))
        )
        assert [v.status_code for v in results] == [202, 202]
        receipt = results[0].json()
        assert results[1].json() == receipt and receipt["objective_id"] == goal
        assert [o["id"] for o in (await client.get(path)).json()["items"]] == [goal]
        assert len((await source_record(client, goal, receipt))["deliveries"]) == 1
        release.set()
        await wait_status(client, item["run_id"], "succeeded")
        live = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert (
            await client.post(
                f"{ROOT}/tasks/{item['id']}/detach",
                headers={**key("detach"), "If-Match": f'"{live["version"]}"'},
                json={"database_epoch": epoch},
            )
        ).status_code == 202
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == path)
            )
        assert (await client.post(path, headers=key("from-home"), json=body)).json() == receipt
        rejected = await client.post(path, headers=key("late"), json=body)
        assert rejected.status_code == 409
        assert len((await client.get(path)).json()["items"]) == 1
        assert sum("Propose the outcomes" in body for body in calls) == 1


async def test_a_replaced_report_holds_a_previously_accepted_followup_at_delivery(tmp_path):
    root = tmp_path / "ledger"
    first, allow_update, revised, finish = (asyncio.Event() for _ in range(4))
    count = 0

    async def respond(_):
        nonlocal count
        count += 1
        if count == 2:
            first.set()
            await allow_update.wait()
        if count in (1, 2):
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": f"Finding {count}"})]
            )
        revised.set()
        await finish.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Review totals", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, _, _, _):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Review "{root}".', "ledger")
        (item,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(first.wait(), 10)
        (old,) = (await client.get(f"{ROOT}/tasks/{item['id']}/reports")).json()["items"]
        await control(client, goal, epoch, "pause")
        note = f"Continue report {old['id']}: follow up on the finding."
        receipt = await send(client, goal, epoch, note, "while-paused")
        assert (await source_record(client, goal, receipt))["deliveries"][0]["state"] == "held"
        allow_update.set()
        await asyncio.wait_for(revised.wait(), 10)
        await control(client, goal, epoch, "resume")
        finish.set()
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                (delivery,) = (await source_record(client, goal, receipt))["deliveries"]
                if delivery["reason"] == "execution_reference_unavailable":
                    break
                await committed.wait()
        assert delivery["state"] == "held" and not await native_inputs(client, item["run_id"])


async def test_an_explicitly_selected_result_keeps_its_version_and_the_users_original_words(
    tmp_path,
):
    root = tmp_path / "ledger"
    published, release = asyncio.Event(), asyncio.Event()

    async def respond(_):
        if not published.is_set():
            published.set()
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": "The July figures."})]
            )
        await release.wait()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check totals", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, _, _, _):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check "{root}".', "ledger")
        (item,) = await dispatched(client, goal, 1)
        async with asyncio.timeout(10):
            while True:
                committed = app.state.connections.business.events_committed
                rows = (await client.get(f"{ROOT}/tasks/{item['id']}/reports")).json()["items"]
                if rows:
                    break
                await committed.wait()
        source = {
            k: v
            for k, v in rows[0].items()
            if k
            in (
                "id",
                "kind",
                "version",
                "digest",
                "workspace_id",
                "workspace_name",
                "task_id",
                "session_id",
                "run_id",
                "generation",
            )
        }
        path = f"{ROOT}/objectives/{goal}/inputs"
        body = {
            "database_epoch": epoch,
            "text": "Recheck the posted total.",
            "continue_from": source,
        }
        for modified in (
            {"digest": "different"},
            {"generation": 42},
            {"workspace_id": "unrelated"},
        ):
            changed = await client.post(
                path, json={**body, "continue_from": {**source, **modified}}, headers=key("changed")
            )
            assert changed.status_code == 409, changed.text
        accepted_result = await client.post(path, json=body, headers=key("selected"))
        assert accepted_result.status_code == 202, accepted_result.text
        receipt = accepted_result.json()
        original = await source_record(client, goal, receipt)
        assert (
            original["text"] == body["text"]
            and original["deliveries"][0]["continue_from"] == source
        )
        release.set()
        await wait_status(client, item["run_id"], "succeeded")
        (native,) = await native_inputs(client, item["run_id"])
        assert native["input"]["content_blocks"][0]["text"] == body["text"]
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == path)
            )
        assert (await client.post(path, json=body, headers=key("selected"))).json() == receipt
        no_source = {k: v for k, v in body.items() if k != "continue_from"}
        assert (await client.post(path, json=no_source, headers=key("selected"))).status_code == 409
