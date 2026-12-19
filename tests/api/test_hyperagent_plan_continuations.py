"""A revised plan must send a new duty to the native task that actually owns it."""

import asyncio
import json
from collections import Counter

import pytest
from sqlalchemy import update

from tests.api.test_hyperagent_deferred_tasks import deferred_release
from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.adapters.storage.api.run_access import read_run_model_routes
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.adapters.storage.internal.persistence.hyperagent import workspace_delivery
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import mandates


async def test_an_older_owner_does_not_reappear_while_a_third_plan_is_pending(tmp_path):
    paths = [tmp_path / name / "project" for name in ("North", "West", "East")]
    lines = [f'Inspect the {p.parent.name} release record in "{p}".' for p in paths]
    deciding, finish = asyncio.Event(), asyncio.Event()
    revisions = iter(enumerate(paths, start=1))

    async def plan(_):
        revision, path = next(revisions)
        if revision == 3:
            deciding.set()
            await finish.wait()
        return {
            "summary": "Review the new release",
            "dependencies": [],
            "proposals": [
                {"outcome": path.parent.name + " release", "workspace_reference": str(path)}
            ],
            "source_assignments": [
                {
                    "input_revision": revision,
                    "quote": lines[revision - 1],
                    "owner_index": 0,
                    "participant_indices": [0],
                }
            ],
        }

    async with dispatch_service(tmp_path, [], planning_reply=plan, hold_execution=True) as (
        app,
        client,
        release,
        invoked,
        _,
    ):
        for path in paths:
            await register(client, path, path.parent.name)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, lines[0], "north")
        try:
            (first,) = await dispatched(client, goal, 1)
            await asyncio.wait_for(invoked.wait(), 10)
            run = await app.state.runs.get(first["run_id"])
            review = RunDeliveryContext(app.state.connections.business, run)

            async def local_criteria():
                _, criteria = await review.outcomes(check_name="acceptance")
                return [c.partition("\n")[2] for c in criteria if c.startswith("criterion:")]

            assert await local_criteria() == [lines[0]]
            await send(client, goal, epoch, lines[1], "west")
            await wait_plan(client, goal, "proposed")
            assert await local_criteria() == []
            await send(client, goal, epoch, lines[2], "east")
            await asyncio.wait_for(deciding.wait(), 10)
            assert await local_criteria() == []
        finally:
            finish.set()
            release.set()


@pytest.mark.parametrize("route", ["name", "repeat-path", "add-workspace"])
async def test_replanning_steers_the_original_running_task_and_preserves_its_unaddressed_peer(
    tmp_path, route
):
    spaces = [tmp_path / name / "project" for name in ("North", "South")]
    original = [f'Inspect the {p.parent.name} ledger in "{p}".' for p in spaces]
    proposals = [
        dict(outcome=p.parent.name + " inspection", workspace_reference=str(p)) for p in spaces
    ]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(original)
    ]
    async with dispatch_service(
        tmp_path, proposals, source_assignments=claims, hold_execution=True
    ) as (app, client, release, invoked, calls):
        for path in spaces:
            await register(client, path, path.parent.name)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(original), "begin")
        before = sorted(await dispatched(client, goal, 2), key=lambda row: row["outcome"])
        await asyncio.wait_for(invoked.wait(), 10)
        extra = (
            f'Inspect adjustment A704 in "{spaces[0]}".'
            if route == "repeat-path"
            else "Inspect the North adjustment A704."
        )
        claims.append(dict(input_revision=2, quote=extra, owner_index=0, participant_indices=[0]))
        addition = extra
        if route == "add-workspace":
            west = tmp_path / "West" / "project"
            await register(client, west, "West")
            new_duty = f'Inspect a separate inventory in "{west}".'
            proposals.append(dict(outcome="West inventory", workspace_reference=str(west)))
            claims.append(
                dict(input_revision=2, quote=new_duty, owner_index=2, participant_indices=[2])
            )
            addition += "\n" + new_duty
        receipt = await send(client, goal, epoch, addition, "adjust")
        assert await send(client, goal, epoch, addition, "adjust") == receipt
        await wait_plan(client, goal, "proposed")
        after = (await placements(client, goal))["items"]
        assert [row["work_item_id"] for row in after[:2]] == [row["id"] for row in before]
        assert len([call for call in calls if "Propose the outcomes" in call]) == 2
        release.set()
        for row in before:
            await wait_status(
                client, row["run_id"], "succeeded", database=app.state.connections.business
            )
        (delivered,) = (await source_record(client, goal, receipt))["deliveries"]
        assert (delivered["work_item_id"], delivered["state"]) == (before[0]["id"], "delivered")
        (steering,) = await native_inputs(client, before[0]["run_id"])
        assert (
            steering["status"] == "applied"
            and steering["input"]["content_blocks"][0]["text"] == extra
        )
        assert not await native_inputs(client, before[1]["run_id"])
        assert not any(
            "A704" in call
            for call in calls
            if "South inspection" in call and "Propose the outcomes" not in call
        )
        if route == "add-workspace":
            all_work = await dispatched(client, goal, 3)
            new_task = next(row for row in all_work if row["outcome"] == "West inventory")
            await wait_status(
                client, new_task["run_id"], "succeeded", database=app.state.connections.business
            )
            assert new_task["session_id"] not in {row["session_id"] for row in before}
            assert not any(
                "A704" in c
                for c in calls
                if "West inventory" in c and "Propose the outcomes" not in c
            )
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == len(proposals)


async def test_revoking_the_replan_source_removes_routes_for_the_native_turn_that_received_it(
    tmp_path,
):
    async with deferred_release(tmp_path) as scope:
        edition = "Recheck the Shipping autumn edition."
        scope.claims.append(
            dict(input_revision=2, quote=edition, owner_index=0, participant_indices=[0])
        )
        scope.checks[0].append(edition)
        scope.calls[0] = 0
        receipt = (await scope.submit(edition)).json()
        await wait_plan(scope.client, scope.goal, "proposed")
        assert (await scope.final())["outcome_count"] == 2
        shipping = await scope.task(0)
        async with scope.db.transaction() as tx:
            assert await read_run_model_routes(
                tx.connection, shipping["session_id"], shipping["run_id"]
            )
            changed = await tx.connection.execute(
                update(mandates)
                .where(mandates.c.id == "mandate:" + receipt["input_id"])
                .values(status="revoked")
            )
            assert changed.rowcount == 1
        async with scope.db.engine.connect() as conn:
            assert not await read_run_model_routes(conn, shipping["session_id"], shipping["run_id"])


async def test_a_later_plan_cannot_reinstate_proof_from_a_revoked_recipient_instruction(tmp_path):
    async with deferred_release(tmp_path) as scope:
        first_note = "Recheck the Shipping summer release."
        scope.claims.append(
            dict(input_revision=2, quote=first_note, owner_index=0, participant_indices=[0])
        )
        scope.checks[0].append(first_note)
        scope.calls[0] = 0
        first = (await scope.submit(first_note)).json()
        await wait_plan(scope.client, scope.goal, "proposed")
        assert (await scope.final())["outcome_count"] == 2
        async with scope.db.transaction() as tx:
            revoked = await tx.connection.execute(
                update(mandates)
                .where(
                    mandates.c.issuer_ref == first["input_id"],
                    mandates.c.work_item_id == scope.tasks[0]["id"],
                )
                .values(status="revoked")
            )
            assert revoked.rowcount == 1
        url = scope.path + "/requirements"

        async def summer_check():
            return next(
                row
                for row in (await scope.client.get(url)).json()["items"]
                if row["text"] == first_note
            )

        assert (await summer_check())["state"] == "evidence_stale"
        next_note = "Inspect the summer Cover."
        scope.claims.append(
            dict(input_revision=3, quote=next_note, owner_index=1, participant_indices=[1])
        )
        scope.checks[1].append(next_note)
        await send(scope.client, scope.goal, scope.epoch, next_note, "cover-summer")
        await wait_plan(scope.client, scope.goal, "proposed")
        current = await summer_check()
        assert current["state"] == "evidence_stale" and not current.get("evidence")


async def test_a_replanned_instruction_withdrawn_before_delivery_shows_why_it_is_on_hold(tmp_path):
    path = tmp_path / "North" / "ledger"
    original = f'Inspect the ledger in "{path}".'
    plans = [dict(outcome="Inspect the ledger", workspace_reference=str(path))]
    claims = [dict(input_revision=1, quote=original, owner_index=0, participant_indices=[0])]
    async with dispatch_service(
        tmp_path, plans, source_assignments=claims, hold_execution=True
    ) as (
        app,
        client,
        release,
        invoked,
        _,
    ):
        await register(client, path, "North")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "begin")
        (first,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(invoked.wait(), 10)
        note = "Inspect the North adjustment."
        claims.append(dict(input_revision=2, quote=note, owner_index=0, participant_indices=[0]))
        receipt = await send(client, goal, epoch, note, "adjust")
        await wait_plan(client, goal, "proposed")
        assert (await source_record(client, goal, receipt))["deliveries"][0]["state"] == "pending"
        db = app.state.connections.business
        async with db.transaction() as tx:
            cancelled = await tx.connection.execute(
                update(mandates)
                .where(mandates.c.id == "mandate:" + receipt["input_id"])
                .values(status="revoked")
            )
            assert cancelled.rowcount == 1
        release.set()
        await wait_status(client, first["run_id"], "succeeded", database=db)
        async with asyncio.timeout(8):
            while True:
                changed = db.events_committed
                row = (await source_record(client, goal, receipt))["deliveries"][0]
                if row["state"] == "held":
                    break
                await changed.wait()
        assert row["reason"] == "source_dispatch_not_authorized"
        assert not await native_inputs(client, first["run_id"])
        assert len((await client.get("/api/v1/sessions")).json()["items"]) == 1


async def test_a_run_finishing_during_replanning_keeps_its_original_proof_across_restart(
    tmp_path, monkeypatch
):
    paths = [tmp_path / name / "project" for name in ("North", "West")]
    original, addition = [f'Inspect the release record in "{path}".' for path in paths]
    proposals = [
        dict(outcome=name + " release", workspace_reference=str(path))
        for name, path in zip(("North", "West"), paths, strict=True)
    ]
    claims = [
        dict(input_revision=i + 1, quote=line, owner_index=i, participant_indices=[i])
        for i, line in enumerate((original, addition))
    ]
    finalizing, deciding, finish, publish = (asyncio.Event() for _ in range(4))
    plan_count = 0
    native_calls = Counter()
    review_calls = Counter()
    first_boot = True
    settle = workspace_delivery.settle_resumed_delivery

    async def settle_after_restart(database):
        # Leave the durable evidence recheck pending when the first service exits.
        return False if first_boot else await settle(database)

    monkeypatch.setattr(workspace_delivery, "settle_resumed_delivery", settle_after_restart)

    async def plan(_message):
        nonlocal plan_count
        plan_count += 1
        if plan_count == 2:
            deciding.set()
            await publish.wait()
        return dict(
            summary="Release checks",
            proposals=proposals[:plan_count],
            dependencies=[],
            source_assignments=claims[:plan_count],
        )

    async def reply(body):
        context = json.dumps(body["messages"], ensure_ascii=False)
        if schema_name(body) == "VerificationReport":
            (index,) = [i for i, path in enumerate(paths) if path.parent.name in context]
            review_calls[index] += 1
            if review_calls[index] == 1:
                return tool_stream([("read_file", {"path": "release.txt"})])
            (observed,) = [m["content"] for m in body["messages"] if m["role"] == "tool"]
            assert paths[index].parent.name in observed
            proof = submission(paths=["release.txt"])["report"]
            proof["acceptance_items"][0].update(
                requirement=(original, addition)[index],
                evidence_kind="inspection",
                evidence=f"release.txt:1 identifies {paths[index].parent.name}.",
            )
            return json_stream(proof)
        index = 0 if "North release" in context else 1
        native_calls[index] += 1
        if native_calls[index] == 1:
            return tool_stream([("read_file", {"path": "release.txt"})])
        if native_calls[index] == 2:
            return chat_stream()
        if index == 0:
            finalizing.set()
            await finish.wait()
        return chat_stream()

    def service():
        return dispatch_service(
            tmp_path, [], planning_reply=plan, main_reply=reply, verification_requested=True
        )

    async with service() as (app, client, *_):
        north, west = [await register(client, p, p.parent.name) for p in paths]
        for path in paths:
            (path / "release.txt").write_text(path.parent.name, encoding="utf-8")
        hold = await change(
            client, west["id"], await client.get(policy_url(west["id"])), "paused", "hold"
        )
        assert hold.status_code == 200
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "release")
        try:
            await asyncio.wait_for(finalizing.wait(), 15)
            (first,) = await dispatched(client, goal, 1)
            assert first["workspace_id"] == north["id"]
            await send(client, goal, epoch, addition, "second-workspace")
            await asyncio.wait_for(deciding.wait(), 15)
            active = await app.state.runs.get(first["run_id"])
            context, criteria = await RunDeliveryContext(
                app.state.connections.business, active
            ).outcomes(check_name="acceptance")
            assert [c.partition("\n")[2] for c in criteria if c.startswith("criterion:")] == [
                original
            ]
            assert addition not in context
            finish.set()
            await wait_status(
                client, first["run_id"], "succeeded", database=app.state.connections.business
            )
            publish.set()
            await wait_plan(client, goal, "proposed")
            url = f"{ROOT}/objectives/{goal}"
            before = (await client.get(url)).json()
            first_check = (await client.get(url + "/requirements")).json()["items"][0]
            assert first_check["state"] == "awaiting_evidence"
            scope = EventScope()
            cursor = await EventLog(app.state.connections.business).start(
                scope, cursor=None, initial="tail"
            )
        finally:
            finish.set()
            publish.set()

    first_boot = False
    async with service() as (app, client, *_):
        async with asyncio.timeout(12):
            while True:
                changed = app.state.connections.business.events_committed
                first_check = (await client.get(url + "/requirements")).json()["items"][0]
                if first_check["state"] == "local_verified":
                    break
                await changed.wait()
        assert first_check["evidence"]["run_id"] == first["run_id"]
        refreshed = (await client.get(url)).json()
        assert refreshed["version"] > before["version"] and refreshed["closure"] == "open"
        assert refreshed["requirements_revision"] == before["requirements_revision"]
        log = EventLog(app.state.connections.business)
        batch = await log.read(scope, cursor)
        assert [
            e.payload["version"]
            for e in batch.events
            if e.type == "hyper.objective.changed" and e.payload["objective_id"] == goal
        ] == [refreshed["version"]]
        completed_run = await app.state.runs.get(first["run_id"])
        async with app.state.connections.business.transaction() as tx:
            await workspace_delivery.publish_workspace_delivery(
                tx, completed_run, announce_reply=False
            )
        assert (await client.get(url)).json()["version"] == refreshed["version"]
        assert (await client.get(url + "/requirements")).json()["items"][0] == first_check
        replayed = (await log.read(scope, batch.cursor)).events
        assert not any(
            e.type in {"hyper.objective.changed", "hyper.notification.published"}
            and e.payload.get("objective_id") == goal
            for e in replayed
        )
        assert (
            await change(client, west["id"], hold, "inherit", "release-west")
        ).status_code == 200
        async with asyncio.timeout(15):
            while True:
                changed = app.state.connections.business.events_committed
                detail = (await client.get(url)).json()
                if detail["closure"] == "completed":
                    break
                await changed.wait()
        assert detail["completion"]["outcome_count"] == 2
        assert native_calls == {0: 3, 1: 3} and plan_count == 2
        assert review_calls == {0: 2, 1: 2}
