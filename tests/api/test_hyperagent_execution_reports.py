"""Project workspace execution while preserving the global acceptance boundary."""

import asyncio
import json

import pytest
from sqlalchemy import insert, select, update

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dependencies import tasks
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_snapshot_continuation import answer
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.adapters.storage.api.hyperagent_reports import result_publication_receipt
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import workspace_reports
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import Run


async def test_a_result_with_a_withdrawn_model_route_exposes_only_its_receipt(tmp_path):
    project = tmp_path / "ledger"
    published = False

    async def respond(body):
        nonlocal published
        if not published and any(
            t["function"]["name"] == "report_to_coordinator" for t in body.get("tools", [])
        ):
            published = True
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {"kind": "result", "summary": "Current ledger finding."},
                    )
                ]
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [dict(outcome="Describe the ledger", workspace_reference=str(project))],
        main_reply=respond,
    ) as (app, client, *_):
        await register(client, project)
        goal = await accepted(
            client, await allow_dispatch(client), f'Describe "{project}".', "receipt"
        )
        task = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{task['id']}")).json()
        run = Run.model_validate(await wait_status(client, detail["run_id"], "succeeded"))
        database = app.state.connections.business
        async with database.transaction() as tx:
            await tx.connection.execute(
                update(workspace_reports)
                .where(workspace_reports.c.run_id == run.id)
                .values(allowed_model_routes={})
            )
        receipt = await result_publication_receipt(database, run)
        assert receipt and receipt["candidate_digest"] and "candidate" not in receipt
        with pytest.raises(ServiceError) as rejected:
            await result_publication_receipt(database, run, include_candidate=True)
        assert rejected.value.status_code == 403
        original = "Implement the ledger and report the results to the coordinator."
        context, _ = await RunDeliveryContext(database, run).outcomes(
            check_name="acceptance", assigned=[AssignedOutcome("input", 0, len(original), original)]
        )
        facts, _ = json.JSONDecoder().raw_decode(context[context.index("{") :])
        assert facts["local_result_publication"] == receipt
        assert "candidate" not in facts["local_result_publication"]


async def test_finished_run_reports_its_published_answer_and_leaves_overall_acceptance_open(
    tmp_path,
):
    directory = tmp_path / "ledger"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Describe the ledger", "workspace_reference": str(directory)}],
        hold_execution=True,
    ) as (app, client, release, invoked, model_calls):
        await register(client, directory)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Describe "{directory}".', "report")
        await asyncio.wait_for(invoked.wait(), 8)
        (item,) = (await tasks(client, goal))["items"]
        path = f"{ROOT}/tasks/{item['id']}"
        detail = (await client.get(path)).json()
        run_id = detail["run_id"]
        assert (item.get("activity"), detail.get("activity")) == ("running", "running")
        assert (await tasks(client, goal, activity="waiting_input"))["items"] == []
        release.set()
        run = await wait_status(client, run_id, "succeeded")
        calls_after_execution = len(model_calls)
        result = (await client.get(path, params={"objective_id": goal})).json()
        assert_design_schema("HyperTaskDetail", result)
        assert result["activity"] == "execution_finished"
        evidence = result["execution"]
        assert (evidence["generation"], evidence["run_status"], evidence["development_status"]) == (
            run["generation"],
            "succeeded",
            "completed",
        )
        assert evidence["checkpoint_id"] == run["checkpoint_ref"]["checkpoint_id"]
        receipt = evidence["delivery"]
        assert receipt["verification_status"] == "not_applicable" and receipt["file_count"] == 0
        reply = (await client.get("/api/v1/messages/" + receipt["message_id"])).json()
        assert reply["role"] == "assistant" and reply["turn_id"] == run["turn_id"]
        assert (receipt["message_digest"], receipt["message_version"]) == (
            reply["content_digest"],
            reply["version"],
        )
        assert (
            result["closure"]
            == (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"]
            == "open"
        )
        assert (
            await client.get(path, params={"objective_id": "another-objective"})
        ).status_code == 404
        assert len(model_calls) == calls_after_execution
        async with app.state.connections.business.engine.connect() as connection:
            changes = list(
                await connection.scalars(
                    select(events.c.payload_json)
                    .where(
                        events.c.type == "hyper.task.changed",
                        events.c.payload_json["task_id"].as_string() == item["id"],
                    )
                    .order_by(events.c.sequence)
                )
            )
        assert [c["run_status"] for c in changes] == ["running", "succeeded"]
        assert changes[-1]["workspace_id"] == item["workspace_id"]
        for change in changes:
            assert_design_schema("HyperTaskEventPayload", change)
        assert all(
            c["objective_id"] == goal and c["generation"] == run["generation"] for c in changes
        )


async def test_global_question_points_to_the_exact_original_and_disappears_after_the_answer(
    tmp_path,
):
    directory = tmp_path / "ledger"
    asked = False

    async def respond(request):
        nonlocal asked
        if not asked:
            asked = True
            return tool_stream([("ask_user", {"prompt": "Which ledger period?"})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Ask for the ledger period", "workspace_reference": str(directory)}],
        main_reply=respond,
    ) as (app, client, *_):
        workspace = await register(client, directory)
        goal = await accepted(
            client, await allow_dispatch(client), f'Review "{directory}".', "question"
        )
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        run_id = (await client.get(path)).json()["run_id"]
        run = await wait_status(client, run_id, "waiting_input")
        (question,) = (await client.get(f"/api/v1/runs/{run_id}/questions")).json()["items"]
        waiting = (await client.get(path)).json()
        assert waiting.get("activity") == "waiting_input"
        assert [q["id"] for q in waiting["execution"]["questions"]] == [question["id"]]
        assert (
            waiting["workspace_id"] == workspace["id"]
            and waiting["session_id"] == run["session_id"]
        )
        assert [
            it["id"] for it in (await tasks(client, goal, activity="waiting_input"))["items"]
        ] == [item["id"]]
        assert [it["id"] for it in (await tasks(client, goal, needs_input=True))["items"]] == [
            item["id"]
        ]
        await answer(client, run_id, question, "November")
        await wait_status(client, run_id, "succeeded")
        assert (await client.get(path)).json()["execution"]["questions"] == []
        assert (await tasks(client, goal, activity="waiting_input"))["items"] == []
        assert (await tasks(client, goal, needs_input=True))["items"] == []


@pytest.mark.parametrize(
    "receipt_kind",
    [
        "legacy",
        "different_digest",
        "earlier_generation",
        "different_grant",
        "old_check",
        "empty_checks",
    ],
)
async def test_only_the_owned_generation_and_published_content_can_supply_an_answer_reference(
    tmp_path, receipt_kind
):
    directory = tmp_path / "report"
    async with dispatch_service(
        tmp_path, [{"outcome": "Summarize the records", "workspace_reference": str(directory)}]
    ) as (app, client, *_):
        await register(client, directory)
        goal = await accepted(
            client, await allow_dispatch(client), f'Summarize "{directory}".', "result"
        )
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        run_id = (await client.get(path)).json()["run_id"]
        await wait_status(client, run_id, "succeeded")
        original = (await client.get(path)).json()["execution"]["delivery"]
        async with app.state.connections.business.transaction() as tx:
            saved = await tx.connection.scalar(
                select(runs.c.snapshot_json).where(runs.c.id == run_id)
            )
            phase = next(
                p
                for p in reversed(saved["phases"])
                if p["phase"] == "response" and p["status"] == "completed"
            )
            receipt = phase["details"]["delivery"]
            if receipt_kind == "legacy":
                del receipt["final_message_digest"], receipt["final_message_version"]
            elif receipt_kind == "different_digest":
                receipt["final_message_digest"] = "sha256:" + "a" * 64
            elif receipt_kind == "earlier_generation":
                phase["generation"] = saved["generation"] + 1
            elif receipt_kind == "different_grant":
                saved["execution_limit"]["id"] = "withdrawn-grant"
            else:
                saved["phases"].append(
                    {
                        "phase": "verify",
                        "generation": saved["generation"],
                        "status": "completed",
                        "details": {
                            "reports": {}
                            if receipt_kind == "empty_checks"
                            else {"browser": "obsolete"},
                            "required_checks": ["browser"],
                        },
                    }
                )
            await tx.connection.execute(
                update(runs).where(runs.c.id == run_id).values(snapshot_json=saved)
            )
        detail = (await client.get(path)).json()
        execution = detail["execution"]
        timeline = await client.get(path + "/instructions", params={"include_replies": True})
        assert timeline.status_code == 200, timeline.text
        (instruction,) = timeline.json()["items"]
        if receipt_kind in {"legacy", "old_check", "empty_checks"}:
            assert instruction["reply"]["message_digest"] == original["message_digest"]
        else:
            assert "reply" not in instruction
        assert detail["closure"] == "open"
        if receipt_kind == "different_grant":
            assert (detail["activity"], detail["run_id"], execution) == (
                "review_required",
                None,
                None,
            )
        elif receipt_kind in {"old_check", "empty_checks"}:
            assert execution["checks"] == [
                {"name": "browser", "required": True, "status": "missing"}
            ]
        elif receipt_kind == "legacy":
            assert execution["delivery"] == original and execution["delivery_gap"] is None
        else:
            assert execution["delivery"] is None
            assert execution["delivery_gap"] == (
                "unverified_answer" if receipt_kind == "different_digest" else "missing_receipt"
            )


async def test_unknown_native_effect_keeps_a_finished_run_visible_for_review(tmp_path):
    directory = tmp_path / "report"
    async with dispatch_service(
        tmp_path, [{"outcome": "Summarize the records", "workspace_reference": str(directory)}]
    ) as (app, client, *_):
        await register(client, directory)
        goal = await accepted(
            client, await allow_dispatch(client), f'Summarize "{directory}".', "effect"
        )
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        run_id = (await client.get(path)).json()["run_id"]
        await wait_status(client, run_id, "succeeded")
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                insert(operations).values(
                    id="retained-effect",
                    version=1,
                    run_id=run_id,
                    owner_key="run:" + run_id,
                    logical_key="retained-effect",
                    status="unknown",
                    snapshot_json={},
                )
            )
        assert [
            row["id"] for row in (await tasks(client, goal, activity="review_required"))["items"]
        ] == [item["id"]]
        assert (await client.get(path)).json()["activity"] == "review_required"
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["closure"] == "open"


async def test_revoked_managed_review_reports_the_original_decision_and_blocks_admission(
    tmp_path, monkeypatch
):
    from tests.api.test_hyperagent_objectives import key
    from tests.api.test_session_starts import wait_job
    from tests.runtime.test_native_approvals import decide
    from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import mandates

    folder = tmp_path / "ledger"
    target = tmp_path / "controlled-note.txt"
    service_data = tmp_path / "service"
    service_data.mkdir()
    calls = 0

    async def reply(_):
        nonlocal calls
        calls += 1
        return (
            tool_stream([("write_file", {"path": str(target), "content": "Reviewed note"})])
            if calls == 1
            else chat_stream()
        )

    async with dispatch_service(
        service_data,
        [{"outcome": "Prepare the note", "workspace_reference": str(folder)}],
        main_reply=reply,
        hold_execution=True,
    ) as (app, client, release_model, invoked, _):
        await register(client, folder)
        epoch = await allow_dispatch(client)
        result = await client.post(
            ROOT + "/objectives",
            headers=key("review-write"),
            json={
                "database_epoch": epoch,
                "text": f'Prepare a note in "{folder}".',
                "execution_settings": {"permission_level": "full"},
            },
        )
        goal = result.json()["objective_id"]
        item = await wait_task(app, client, goal, "dispatched")
        path = f"{ROOT}/tasks/{item['id']}"
        owner = (await client.get(path)).json()
        await asyncio.wait_for(invoked.wait(), 5)
        session_path = "/api/v1/sessions/" + owner["session_id"]
        current = await client.get(session_path)
        tightened = await client.patch(
            session_path,
            headers={"If-Match": current.headers["etag"]},
            json={"permission_level": "workspace_full"},
        )
        assert tightened.status_code == 200
        release_model.set()
        run = await wait_status(client, owner["run_id"], "waiting_approval")
        (approval,) = (await client.get("/api/v1/approvals", params={"run_id": run["id"]})).json()[
            "items"
        ]
        detail = (await client.get(path)).json()
        assert [a["id"] for a in detail["execution"]["approvals"]] == [approval["id"]]
        saver = app.state.connections.saver
        original = saver.aget_tuple
        entered, release = asyncio.Event(), asyncio.Event()

        async def hold(config):
            if (
                config["configurable"].get("checkpoint_id")
                == run["checkpoint_ref"]["checkpoint_id"]
            ):
                entered.set()
                await release.wait()
            return await original(config)

        monkeypatch.setattr(saver, "aget_tuple", hold)
        try:
            recorded = await decide(client, approval, "approve")
            assert recorded.status_code == 200 and not recorded.json()["resume_queued"]
            await asyncio.wait_for(entered.wait(), 3)
            assert (await client.get(path)).json()["activity"] == "verifying_checkpoint"
            async with app.state.connections.business.transaction() as tx:
                await tx.connection.execute(
                    update(mandates)
                    .where(mandates.c.id == run["execution_limit"]["mandate_id"])
                    .values(status="revoked")
                )
        finally:
            release.set()
        finished = await wait_job(client, recorded.json()["approval"]["continuation_job_id"])
        assert finished["status"] == "failed"
        assert (await client.get(path)).json()["activity"] == "review_required"
        assert calls == 1 and not target.exists()
