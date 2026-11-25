"""Reading progress and asking for a report analysis must not reassign workspace work."""

import asyncio
import json

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_hyperagent_directed_inputs import native_inputs, send, source_record
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import client as client
from tests.api.test_hyperagent_objectives import open_local
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.service.internal.application.database_maintenance import DatabaseMaintenance


async def test_progress_question_returns_the_current_work_without_replacing_the_plan(tmp_path):
    project = tmp_path / "ledger"
    plan = [{"outcome": "Review the ledger", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan, hold_execution=True) as (
        _,
        client,
        release,
        invoked,
        calls,
    ):
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Review "{project}".', "goal")
        (task,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(invoked.wait(), 8)
        endpoint = f"{ROOT}/objectives/{goal}"
        before = (await client.get(endpoint)).json()
        count = len(calls)
        question = "\u76ee\u524d\u8fdb\u5ea6\u5982\u4f55\uff1f"
        asked = await send(client, goal, epoch, question, "progress")
        assert await send(client, goal, epoch, question, "progress") == asked
        entry = await source_record(client, goal, asked)
        assert entry["delivery_state"] == "status_report", entry
        status = entry["inquiry"]["snapshot"]
        assert status["activities"] == {"running": 1} and status["closure"] == "open"
        assert status["highlights"] == [
            {
                "task_id": task["id"],
                "workspace_name": task["workspace_name"],
                "outcome": "Review the ledger",
                "activity": "running",
            }
        ]
        assert status["plan_revision"] == before["planning"]["input_revision"]
        assert status["captured_at"] and entry["text"] == question
        after = (await client.get(endpoint)).json()
        for field in (
            "input_revision",
            "requirements_revision",
            "version",
            "control_epoch",
            "planning",
            "work_item_count",
        ):
            assert after[field] == before[field], field
        assert not await native_inputs(client, task["run_id"])
        assert len(calls) == count
        release.set()
        await wait_status(client, task["run_id"], "succeeded")
        assert (await source_record(client, goal, asked))["inquiry"]["snapshot"] == status
        next_read = await send(client, goal, epoch, "How is it going?", "progress-again")
        assert (await source_record(client, goal, next_read))["inquiry"]["snapshot"][
            "activities"
        ] == {"execution_finished": 1}
        assert (await client.get(endpoint)).json()["work_item_count"] == 1


async def test_a_work_request_that_mentions_progress_still_reaches_planning(tmp_path):
    project = tmp_path / "ledger"
    plan = [{"outcome": "Review the ledger", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan) as (_, client, *_):
        await register(client, project)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, "Prepare the ledger.", "start")
        message = "Check progress and add a printable export."
        request = await send(client, goal, epoch, message, "more-work")
        result = await source_record(client, goal, request)
        assert not result.get("inquiry")
        assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["input_revision"] == 2


async def test_report_review_uses_the_published_workspace_summary_and_returns_a_versioned_source(
    tmp_path,
    monkeypatch,
):
    project = tmp_path / "ledger"
    shared = "The reader expects version 7; the exporter still writes version 6. REPORT_79."
    private = "PRIVATE_WORKSPACE_CHAT_52"
    reviews = []
    offered = []

    async def respond(body):
        prompt = json.dumps(body.get("messages", []))
        if "Analyze the workspace reports" in prompt:
            reviews.append(prompt)
            return json_stream(
                {
                    "summary": "The two versions differ.",
                    "next_steps": ["Align the exporter with version 7."],
                    "source_numbers": [1],
                }
            )
        if not offered:
            offered.append(body)
            return tool_stream([("report_to_coordinator", {"kind": "result", "summary": shared})])
        return chat_stream().replace("Hello", private)

    plan = [{"outcome": "Review ledger compatibility", "workspace_reference": str(project)}]
    async with dispatch_service(tmp_path, plan, main_reply=respond) as (app, client, *_):
        finished = asyncio.get_running_loop().create_future()
        finish = app.state.jobs.finish

        async def observe_finish(lease, status, **kwargs):
            committed = await finish(lease, status, **kwargs)
            if lease.job.kind == "hyper_review" and status == "succeeded":
                finished.set_result((lease, kwargs, committed))
            return committed

        monkeypatch.setattr(app.state.jobs, "finish", observe_finish)
        space = await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Review "{project}".', "initial")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        reports = await client.get(f"{ROOT}/tasks/{work['id']}/reports")
        assert reports.status_code == 200, reports.text
        (report,) = reports.json()["items"]
        assert (report["summary"], report["workspace_id"], report["run_id"]) == (
            shared,
            space["id"],
            work["run_id"],
        )
        route = f"{ROOT}/tasks/{work['id']}/reports"
        assert (
            await client.get(route, params={"objective_id": "unrelated", "report_id": report["id"]})
        ).status_code == 404
        assert not (
            await client.get(route, params={"objective_id": goal, "report_id": "other-report"})
        ).json()["items"]
        assert not reviews
        before = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        request = await send(client, goal, epoch, "/review What needs attention?", "review")
        assert await send(client, goal, epoch, "/review What needs attention?", "review") == request
        async with asyncio.timeout(8):
            while True:
                committed = app.state.connections.business.events_committed
                inquiry = (await source_record(client, goal, request))["inquiry"]
                if inquiry["status"] not in ("queued", "running"):
                    break
                await committed.wait()
        assert inquiry["status"] == "answered", inquiry
        assert inquiry["analysis"]["next_steps"] == ["Align the exporter with version 7."]
        assert inquiry["model_ref"] == "first/test-model"
        assert [s["id"] for s in inquiry["sources"]][
            inquiry["analysis"]["source_numbers"][0] - 1
        ] == report["id"]
        assert len(reviews) == 1 and shared in reviews[0] and private not in reviews[0]
        context = f"{ROOT}/objectives/{goal}/context"
        decisions = await client.get(context, params={"decision_id": inquiry["id"]})
        assert decisions.status_code == 200, decisions.text
        (receipt,) = decisions.json()["items"]
        assert receipt["kind"] == "report_review" and receipt["source_count"] == 3
        source_page = f"{context}/{receipt['id']}/sources"
        listed = await client.get(source_page)
        original, question, cited = listed.json()["items"]
        assert [row["kind"] for row in (original, question, cited)] == [
            "user_input",
            "user_input",
            "workspace_report",
        ]
        assert (
            question["input_id"] == request["input_id"]
            and original["input_id"] != question["input_id"]
        )
        assert all(row["available"] and row["included"] for row in (original, question, cited))
        assert (
            cited["report"] == inquiry["sources"][0]
            and private not in listed.text
            and shared not in listed.text
        )
        lease, arguments, committed = await asyncio.wait_for(finished, 8)
        job = (await client.get(f"/api/v1/jobs/{lease.job.id}")).json()
        assert inquiry["responded_at"] == job["updated_at"]
        replayed = await finish(lease, "succeeded", **arguments)
        assert replayed.model_dump(mode="json") == committed.model_dump(mode="json")
        assert (
            shared not in replayed.model_dump_json()
            and "Align the exporter" not in replayed.model_dump_json()
        )
        messages = (await client.get(f"/api/v1/sessions/{work['session_id']}/messages")).json()[
            "items"
        ]
        assert any(private in json.dumps(message["content_blocks"]) for message in messages)
        after = (await client.get(f"{ROOT}/objectives/{goal}")).json()
        for field in (
            "closure",
            "input_revision",
            "requirements_revision",
            "work_item_count",
            "planning",
        ):
            assert after[field] == before[field]
        detached = await change(client, f"{ROOT}/tasks/{work['id']}", "detach", epoch, "detach")
        assert detached.status_code == 202, detached.text
        inaccessible = (await client.get(source_page)).json()["items"][-1]
        assert inaccessible["resource_id"] == report["id"] and not inaccessible["available"]
        assert "report" not in inaccessible
        withdrawn = (await source_record(client, goal, request))["inquiry"]
        assert withdrawn["status"] == "superseded"
        assert not withdrawn["analysis"] and not withdrawn["sources"]


async def test_decision_report_triggers_one_analysis_without_creating_a_user_message(tmp_path):
    root = tmp_path / "catalog"
    calls = []
    advice = {
        "summary": "The versions disagree.",
        "next_steps": ["Confirm the target version."],
        "source_numbers": [1],
    }

    async def respond(body):
        prompt = json.dumps(body["messages"])
        if "Analyze the workspace reports" in prompt:
            assert "Version seven needs confirmation" in prompt
            calls.append(prompt)
            return json_stream(advice)
        if "Version seven needs confirmation" not in prompt and "report_id" not in prompt:
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {"kind": "needs_decision", "summary": "Version seven needs confirmation."},
                    )
                ]
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect the catalog", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{root}".', "initial")
        (work,) = await dispatched(client, goal, 1)
        await wait_status(client, work["run_id"], "succeeded")
        (report,) = (await client.get(f"{ROOT}/tasks/{work['id']}/reports")).json()["items"]
        assert report["review_id"]
        path = f"{ROOT}/objectives/{goal}/reviews/{report['review_id']}"
        async with asyncio.timeout(8):
            while True:
                changed = app.state.connections.business.events_committed
                response = await client.get(path)
                assert response.status_code == 200, response.text
                receipt = response.json()
                if receipt["status"] not in ("queued", "running"):
                    break
                await changed.wait()
        assert receipt["analysis"] == advice and [r["id"] for r in receipt["sources"]] == [
            report["id"]
        ]
        assert len(calls) == 1
        assert len((await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]) == 1
        notices = (await client.get(f"{ROOT}/notifications")).json()["items"]
        (notice,) = [n for n in notices if n["purpose"] == "workspace_report"]
        assert notice["source"]["id"] == report["id"] and notice["source"]["task_id"] == work["id"]
        assert (await client.get(path.replace(goal, "another-goal"))).status_code == 404
    restarted = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restarted.router.lifespan_context(restarted), open_local(restarted) as restored:
        assert (await restored.get(path)).json() == receipt
        reopened = (await restored.get(f"{ROOT}/tasks/{work['id']}/reports")).json()["items"]
        assert reopened == [report]
    maintenance = DatabaseMaintenance(AppSettings(data_dir=tmp_path))
    backup = await asyncio.to_thread(maintenance.backup)
    envelope = await asyncio.to_thread(maintenance.restore, backup)
    await asyncio.to_thread(
        maintenance.activate, envelope.report.restore_id, envelope.review_digest
    )
    recovered = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with recovered.router.lifespan_context(recovered), open_local(recovered) as restored:
        assert (await restored.get(ROOT)).json()["database_epoch"] != epoch
        held = (await restored.get(path)).json()
        assert (
            held["reason"] == "recovery_review_required"
            and not held["analysis"]
            and not held["sources"]
        )
        assert not (await restored.get(f"{ROOT}/tasks/{work['id']}/reports")).json()["items"]


async def test_review_without_a_planning_model_records_the_reason_locally(client):
    epoch = (await client.get(ROOT)).json()["database_epoch"]
    goal = await accepted(client, epoch, "Inspect the ledger.", "goal")
    asked = await send(client, goal, epoch, "What do the workspace reports say?", "review")
    entry = await source_record(client, goal, asked)
    assert entry["inquiry"]["status"] == "blocked"
    assert entry["inquiry"]["reason"] == "no_workspace_reports"
    assert (await client.get(f"{ROOT}/objectives/{goal}")).json()["input_revision"] == 1


async def finished_review(app, client, path):
    async with asyncio.timeout(8):
        while True:
            event = app.state.connections.business.events_committed
            response = await client.get(path)
            assert response.status_code == 200, response.text
            if response.json()["status"] not in ("queued", "running"):
                return response.json()
            await event.wait()


@pytest.mark.parametrize("citation", [1, 2])
async def test_review_of_native_delivery_uses_only_its_receipt_and_validates_the_citation(
    tmp_path, citation
):
    root = tmp_path / "reader"
    private = "PRIVATE_NATIVE_FINAL"
    model_inputs = []

    async def respond(body):
        prompt = json.dumps(body["messages"])
        if "Analyze the workspace reports" in prompt:
            model_inputs.append(prompt)
            return json_stream(
                {
                    "summary": "The workspace replied.",
                    "next_steps": [],
                    "source_numbers": [citation],
                }
            )
        return chat_stream().replace("Hello", private)

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect the reader", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{root}".', "reader")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        history = (await client.get(f"/api/v1/sessions/{task['session_id']}/messages")).json()[
            "items"
        ]
        (actual,) = [
            row
            for row in history
            if row["role"] == "assistant" and private in json.dumps(row["content_blocks"])
        ]
        asked = await send(client, goal, epoch, "/review Which workspace replied?", "review")
        read = await finished_review(
            app, client, f"{ROOT}/objectives/{goal}/reviews/{asked['input_id']}"
        )
        assert len(model_inputs) == 1 and private not in model_inputs[0]
        assert "The workspace published its final reply." in model_inputs[0]
        if citation == 1:
            (ref,) = read["sources"]
            assert read["status"] == "answered" and ref["kind"] == "delivery"
            assert (ref["id"], ref["digest"], ref["version"]) == (
                actual["id"],
                actual["content_digest"],
                actual["version"],
            )
        else:
            assert (
                read["reason"] == "invalid_report_citation"
                and not read["analysis"]
                and not read["sources"]
            )


@pytest.mark.parametrize("kind", ["result", "delivery"])
async def test_reassociation_retires_previous_directory_evidence_from_reviews(tmp_path, kind):
    root = tmp_path / "ledger"
    reviews = []
    reported = False

    async def respond(body):
        nonlocal reported
        prompt = json.dumps(body["messages"])
        if "Analyze the workspace reports" in prompt:
            reviews.append(prompt)
            return json_stream(
                {"summary": "Ledger checked.", "next_steps": [], "source_numbers": [1]}
            )
        if kind == "result" and not reported:
            reported = True
            return tool_stream(
                [
                    (
                        "report_to_coordinator",
                        {"kind": "result", "summary": "First ledger reconciled."},
                    )
                ]
            )
        return chat_stream()

    plan = [{"outcome": "Check ledger", "workspace_reference": str(root)}]
    async with dispatch_service(tmp_path, plan, main_reply=respond) as (app, client, *_):
        ws = await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check ledger in "{root}".', "ledger")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        base = f"{ROOT}/objectives/{goal}/reviews/"
        first = await send(client, goal, epoch, "/review Check the ledger.", "before")
        initial = await finished_review(app, client, base + first["input_id"])
        assert initial["status"] == "answered" and [s["kind"] for s in initial["sources"]] == [kind]
        target = tmp_path / "replacement"
        target.mkdir()
        ws_url = "/api/v1/workspaces/" + ws["id"]
        version = (await client.get(ws_url)).headers["etag"]
        moved = await client.post(
            ws_url + "/reassociate",
            json={"root_path": str(target)},
            headers={"If-Match": version, "Idempotency-Key": "new-location"},
        )
        assert moved.status_code == 200, moved.text
        prior = (await client.get(base + first["input_id"])).json()
        again = await send(client, goal, epoch, "/review What is current?", "after")
        following = await finished_review(app, client, base + again["input_id"])
        assert prior["status"] == "superseded" and prior["analysis"] is None
        assert following["reason"] == "no_workspace_reports" and not following["sources"]
        assert len(reviews) == 1
        (source,) = initial["sources"]
        history_url = (
            f"{ROOT}/tasks/{task['id']}/reports"
            if kind == "result"
            else f"/api/v1/sessions/{task['session_id']}/messages"
        )
        history = (await client.get(history_url)).json()["items"]
        assert any(entry["id"] == source["id"] for entry in history)


@pytest.mark.parametrize("withdraw_when", ["waiting_for_capacity", "answer_in_flight"])
async def test_withdrawing_a_workspace_source_prevents_sending_or_publishing_its_review(
    tmp_path, withdraw_when
):
    root = tmp_path / "stock"
    marker = "Only the bound inventory team shared this text."
    entered, finish = asyncio.Event(), asyncio.Event()
    workspace_calls = 0

    async def respond(body):
        nonlocal workspace_calls
        if "Analyze the workspace reports" in json.dumps(body["messages"]):
            entered.set()
            await finish.wait()
            return json_stream({"summary": marker, "next_steps": [], "source_numbers": [1]})
        workspace_calls += 1
        if workspace_calls == 1:
            return tool_stream([("report_to_coordinator", {"kind": "result", "summary": marker})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect stock", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, *_):
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Check stock in "{root}".', "stock")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        capacity = app.state.memory_extraction.model.capacity
        permits = (
            app.state.settings.limits.concurrent_model_requests
            if withdraw_when == "waiting_for_capacity"
            else 0
        )
        for _ in range(permits):
            await capacity.acquire()
        try:
            req = await send(client, goal, epoch, "/review Check stock risks", "stock-risks")
            path = f"{ROOT}/objectives/{goal}/reviews/{req['input_id']}"
            if permits:
                async with asyncio.timeout(8):
                    while True:
                        changed = app.state.connections.business.events_committed
                        if (await client.get(path)).json()["status"] == "running":
                            break
                        await changed.wait()
            else:
                await asyncio.wait_for(entered.wait(), 8)
            assert (
                await change(client, f"{ROOT}/tasks/{task['id']}", "detach", epoch, "release-stock")
            ).status_code == 202
        finally:
            for _ in range(permits):
                capacity.release()
            finish.set()
        result = await finished_review(app, client, path)
        assert result["reason"] == "report_sources_changed" and result["analysis"] is None
        assert not result["sources"] and entered.is_set() == (permits == 0)


@pytest.mark.parametrize("omit_one", [False, True])
async def test_a_coalesced_round_only_answers_when_it_cites_all_its_pending_decisions(
    tmp_path, monkeypatch, omit_one
):
    root = tmp_path / "archive"
    markers = [
        "Confirm the input version.",
        "Resolve the output format.",
        "Choose the release date.",
    ]
    reports = []
    prompts = []
    first_started, last_written = asyncio.Event(), asyncio.Event()

    async def respond(body):
        prompt = json.dumps(body["messages"])
        if "Analyze the workspace reports" in prompt:
            prompts.append(prompt)
            first_started.set()
            if len(prompts) == 1:
                await last_written.wait()
            cited = [1, 2] if len(prompts) == 1 and not omit_one else [1]
            return json_stream(
                {"summary": "Awaiting decisions.", "next_steps": [], "source_numbers": cited}
            )
        if len(reports) == 2:
            allow_claim.set()
            app.state.job_dispatcher.notify()
            await asyncio.wait_for(first_started.wait(), 8)
        if len(reports) < 3:
            text = markers[len(reports)]
            reports.append(text)
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": text})]
            )
        last_written.set()
        return chat_stream()

    allow_claim = asyncio.Event()
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect archive", "workspace_reference": str(root)}],
        main_reply=respond,
    ) as (app, client, *_):
        claim = app.state.jobs.claim_next

        async def eligible(kinds, **kwargs):
            return await claim(
                kinds if allow_claim.is_set() else kinds - {"hyper_review"}, **kwargs
            )

        monkeypatch.setattr(app.state.jobs, "claim_next", eligible)
        await register(client, root)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, f'Inspect "{root}".', "archive")
        (task,) = await dispatched(client, goal, 1)
        await wait_status(client, task["run_id"], "succeeded")
        rows = (await client.get(f"{ROOT}/tasks/{task['id']}/reports")).json()["items"]
        rounds = {r["summary"]: r["review_id"] for r in rows}
        assert rounds[markers[0]] == rounds[markers[1]] != rounds[markers[2]]
        for review in set(rounds.values()):
            settled = await finished_review(
                app, client, f"{ROOT}/objectives/{goal}/reviews/{review}"
            )
            if omit_one and review == rounds[markers[0]]:
                assert (settled["status"], settled["reason"], settled["analysis"]) == (
                    "blocked",
                    "missing_decision_source",
                    None,
                )
            else:
                assert settled["status"] == "answered", settled
        assert len(prompts) == 2 and all(m in prompts[0] for m in markers[:2])
        assert markers[2] not in prompts[0] and markers[2] in prompts[1]
