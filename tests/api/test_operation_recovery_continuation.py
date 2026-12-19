"""Observers and explicit continuation after one or more native operation results change."""

import asyncio

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_task
from tests.api.test_hyperagent_dispatch import register as register_workspace
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted
from tests.api.test_hyperagent_task_controls import wait_activity
from tests.api.test_operation_recovery_sources import recovery_path
from tests.api.test_operations import app as app
from tests.api.test_operations import client as client
from tests.api.test_operations import evidence, register
from tests.api.test_operations import running as running
from zeekagent.adapters.storage.api.event_log import EventScope


async def abort_review(client, page, ref, artifact):
    return await client.post(
        f"/api/v1/operations/{ref['id']}/resolutions",
        headers={"If-Match": f'"{ref["version"]}"', "Idempotency-Key": "review-" + ref["id"]},
        json={
            "expected_version": ref["version"],
            "action_digest": ref["action_digest"],
            "database_epoch": page["database_epoch"],
            "outcome": "abort",
            "evidence_artifact_ids": [artifact["id"]],
            "note": "The verifier was interrupted before a receipt.",
        },
    )


async def resume_checkpoint(client, run, checkpoint, key):
    return await client.post(
        f"/api/v1/runs/{run.id}/resume",
        headers={"If-Match": f'"{run.version}"', "Idempotency-Key": key},
        json={
            "expected_version": run.version,
            "expected_generation": run.generation,
            "action": "continue",
            "checkpoint_ref": checkpoint.model_dump(mode="json"),
        },
    )


async def test_reconciliation_updates_another_observer_and_keeps_the_checkpoint_under_user_control(
    tmp_path,
):
    project = tmp_path / "packing"
    plan = [{"outcome": "Review the receipt", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        app,
        http,
        release,
        invoked,
        _,
    ):
        await register_workspace(http, project)
        epoch = await allow_dispatch(http)
        goal = await accepted(http, epoch, f'Review the receipt in "{project}".', "review-once")
        task = await wait_task(app, http, goal, "dispatched")
        await asyncio.wait_for(invoked.wait(), 8)
        task_path = f"{ROOT}/tasks/{task['id']}"
        run = await app.state.runs.get((await http.get(task_path)).json()["run_id"])
        operations = []
        for key in ("packing", "receipt"):
            item = await register(app, run, key, {"tool": "read_receipt", "path": key})
            await app.state.operations.record_start(item.id, item.version)
            operations.append(item.id)
        for identifier in operations:
            await app.state.operations.quarantine(identifier)
        release.set()

    async with dispatch_service(tmp_path, plan) as (app, http, *_):
        run = await app.state.runs.get(run.id)
        assert run.status == "recovery_required" and run.checkpoint_sync == "confirmed"
        original_checkpoint = run.checkpoint_ref
        assert original_checkpoint is not None
        ref_path = recovery_path(run)
        artifact = await evidence(http)
        scope = EventScope(run_id=run.id, exclude_deltas=True)
        cursor = await app.state.events.start(scope, cursor=None, initial="tail")
        global_scope = EventScope(exclude_deltas=True)
        global_cursor = await app.state.events.start(global_scope, cursor=None, initial="tail")
        page = (await http.get(ref_path)).json()
        assert {ref["id"] for ref in page["items"]} == set(operations)
        for i, ref in enumerate(page["items"]):
            result = await abort_review(http, page, ref, artifact)
            assert result.status_code == 200, result.text
            replay = await abort_review(http, page, ref, artifact)
            assert replay.status_code == 200 and replay.json() == result.json()
            visible = (await http.get(task_path)).json()
            current = visible["execution"]
            assert (
                visible["activity"] == "review_required"
                and current["checkpoint_id"] == original_checkpoint.checkpoint_id
            )
            assert bool(current.get("has_unknown_operations")) == (i == 0)
            assert len((await http.get(ref_path)).json()["items"]) == 1 - i
            review_events = await app.state.events.read(scope, cursor)
            notices = [e for e in review_events.events if e.type == "run.recovery.changed"]
            assert len(notices) == 1
            notice = notices[0]
            assert_design_schema("RunRecoveryChangedEvent", notice.model_dump(mode="json"))
            assert (notice.session_id, notice.run_id, notice.generation) == (
                run.session_id,
                run.id,
                run.generation,
            )
            assert notice.payload == {
                "operation_id": ref["id"],
                "operation_version": result.json()["version"],
                "operation_generation": ref["generation"],
                "status": "failed",
                "source": "user",
            }
            cursor = review_events.cursor
            changes = await app.state.events.read(global_scope, global_cursor)
            assert any(
                e.type == "hyper.task.changed" and e.payload.get("task_id") == task["id"]
                for e in changes.events
            )
            assert not any(e.type == "hyper.notification.published" for e in changes.events)
            global_cursor = changes.cursor
            latest = await app.state.runs.get(run.id)
            assert (
                latest.status == "recovery_required"
                and latest.checkpoint_ref == original_checkpoint
            )
            if i == 0:
                assert current["reason"] == run.reason
                denied = await resume_checkpoint(
                    http, latest, original_checkpoint, "before-last-review"
                )
                assert denied.status_code == 409, denied.text
            else:
                assert (
                    current["reason"]
                    == latest.reason
                    == "The previously unknown operation results have been reviewed."
                )
        resumed = await resume_checkpoint(
            http, latest, original_checkpoint, "continue-from-original"
        )
        assert resumed.status_code == 202, resumed.text
        finished = await wait_activity(app, http, task_path, "execution_finished")
        assert finished["run_id"] == run.id
        assert (finished["execution"]["run_status"], finished["execution"]["generation"]) == (
            "succeeded",
            run.generation,
        )
        assert {
            row["id"]: row["status"]
            for row in (await http.get(f"/api/v1/runs/{run.id}/operations")).json()["items"]
        } == {identifier: "failed" for identifier in operations}


async def test_settlement_preserves_a_separate_native_recovery_reason(app, client, running):
    item = await register(app, running, "interrupted-receipt")
    await app.state.operations.record_start(item.id, item.version)
    await app.state.runs.recover_interrupted()
    owner = await app.state.runs.get(running.id)
    assert owner.status == "recovery_required"
    await app.state.operations.quarantine(item.id)
    page = (await client.get(recovery_path(running))).json()
    ref = page["items"][0]
    artifact = await evidence(client)
    result = await abort_review(client, page, ref, artifact)
    assert result.status_code == 200, result.text
    assert (await client.get(recovery_path(running))).json()["items"] == []
    assert (await app.state.runs.get(running.id)).reason == owner.reason


@pytest.mark.parametrize("outcome", ["succeeded", "unknown"])
async def test_late_executor_result_refreshes_the_original_recovery(app, client, running, outcome):
    pending = await register(app, running, "still-executing")
    lease = await app.state.operations.record_start(pending.id, pending.version)
    reviewed = await register(app, running, "needs-review")
    await app.state.operations.record_start(reviewed.id, reviewed.version)
    await app.state.operations.quarantine(reviewed.id)
    path = recovery_path(running)
    page = (await client.get(path)).json()
    ref = page["items"][0]
    artifact = await evidence(client)
    decision = await abort_review(client, page, ref, artifact)
    assert decision.status_code == 200, decision.text
    after = (await client.get(path)).json()
    assert after["items"] == [] and after.get("has_running_operations") is True
    scope = EventScope(run_id=running.id)
    tail = await app.state.events.start(scope, cursor=None, initial="tail")
    await app.state.operations.record_result(lease, outcome, None)
    await app.state.operations.record_result(lease, outcome, None)
    completed = (await client.get(path)).json()
    assert not completed.get("has_running_operations")
    assert [ref["id"] for ref in completed["items"]] == (
        [pending.id] if outcome == "unknown" else []
    )
    if outcome == "unknown":
        assert (
            await app.state.runs.get(running.id)
        ).reason == "An operation has an unknown external result."
    changes = [
        e
        for e in (await app.state.events.read(scope, tail)).events
        if e.type == "run.recovery.changed"
    ]
    assert [
        (e.payload["operation_id"], e.payload["source"], e.payload["status"]) for e in changes
    ] == [(pending.id, "executor", outcome)]
