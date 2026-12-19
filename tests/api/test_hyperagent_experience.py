"""Only confirmed, still-attributable lessons from published work can inform another goal."""

import asyncio
import json

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_objectives import key, open_local
from tests.api.test_hyperagent_planning import document, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_task_controls import change
from tests.integration.test_models import chat_stream, event
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app

REPORT = "For ferry handoffs the signed manifest caught a missing crate before departure."
LESSON = "For ferry handoffs, reconcile the cargo against the signed manifest."
PRIVATE = "PRIVATE_PROJECT_CONVERSATION_7291"


async def preference_matching(app, client, text):
    async with asyncio.timeout(8):
        while True:
            changed = app.state.connections.business.events_committed
            page = await client.get(ROOT + "/memories")
            assert page.status_code == 200, page.text
            if rows := [row for row in page.json()["items"] if row["content"] == text]:
                assert len(rows) == 1
                return rows[0]
            await changed.wait()


@pytest.mark.parametrize(
    "outcome", ["accept", "forget", "detach_during_extraction", "disable_during_extraction"]
)
async def test_report_lesson_requires_confirmation_and_the_original_workspace(outcome, tmp_path):
    project = tmp_path / "ferry"
    started, release = asyncio.Event(), asyncio.Event()
    extracted = []
    reported = False

    async def reply(body):
        nonlocal reported
        prompt = str(body["messages"])
        if "Infer reusable coordination lessons" in prompt:
            extracted.append(prompt)
            started.set()
            await release.wait()
            return json_stream({"lessons": [{"content": LESSON, "quote": "the signed manifest"}]})
        if "Analyze the workspace reports" in prompt:
            return json_stream(
                {"summary": "Review the manifest.", "next_steps": [], "source_numbers": [1]}
            )
        if not reported:
            reported = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": REPORT})]
            )
        return chat_stream().replace("Hello", PRIVATE)

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Inspect the ferry", "workspace_reference": str(project)}],
        memory=True,
        main_reply=reply,
    ) as (app, client, _, _, calls):
        workspace = await register(client, project)
        epoch = await allow_dispatch(client)
        assert (await client.get("/api/v1/service/settings")).json()["memory"][
            "automatic_extraction"
        ]
        goal = await accepted(client, epoch, f'Inspect "{project}".', "goal")
        (work,) = await dispatched(client, goal, 1)
        task = f"{ROOT}/tasks/{work['id']}"
        try:
            await asyncio.wait_for(started.wait(), 8)
            if outcome == "detach_during_extraction":
                assert (await change(client, task, "detach", epoch, "withdraw")).status_code == 202
            elif outcome == "disable_during_extraction":
                settings = await client.get("/api/v1/service/settings")
                saved = await client.patch(
                    "/api/v1/service/settings",
                    headers={**key("disable"), "If-Match": settings.headers["etag"]},
                    json={"memory": {**settings.json()["memory"], "automatic_extraction": False}},
                )
                assert saved.status_code == 200, saved.text
        finally:
            release.set()
        if outcome in {"detach_during_extraction", "disable_during_extraction"}:
            async with asyncio.timeout(8):
                while True:
                    changed = app.state.connections.business.events_committed
                    page = await client.get("/api/v1/memory-extraction-jobs")
                    assert page.status_code == 200, page.text
                    jobs = [
                        row for row in page.json()["items"] if row["kind"] == "hyper_experience"
                    ]
                    if jobs and jobs[0]["status"] == "succeeded":
                        result = jobs[0]["result"]
                        assert_design_schema("HyperExperienceJobResult", result)
                        assert result["proposed"] == 0
                        expected = (
                            "experience_source_changed"
                            if outcome == "detach_during_extraction"
                            else "permission_denied"
                        )
                        assert result["reason"] == expected
                        break
                    await changed.wait()
            assert not (await client.get(ROOT + "/memories")).json()["items"]
            return
        await wait_status(client, work["run_id"], "succeeded")
        candidate = await preference_matching(app, client, LESSON)
        assert_design_schema("CoordinationMemory", candidate)
        (report,) = (await client.get(task + "/reports")).json()["items"]
        assert candidate["basis"]["strength"] == "inferred_experience"
        basis = candidate["basis"]
        assert (
            basis["report"]["id"] == report["id"] and basis["report"]["digest"] == report["digest"]
        )
        assert REPORT[basis["start_offset"] : basis["end_offset"]] == "the signed manifest"
        assert len(extracted) == 1 and REPORT in extracted[0] and PRIVATE not in extracted[0]
        assert str(project) not in extracted[0]
        identity = candidate["id"]
        direct = ROOT + "/memories/" + identity

        async def next_plan(token):
            another = await accepted(client, epoch, "Review ferry handoffs and cargo.", token)
            await wait_plan(client, another, "proposed")
            return next(prompt for prompt in reversed(calls) if "Propose the outcomes" in prompt)

        assert LESSON not in await next_plan("before")
        action = "confirm" if outcome == "accept" else "forget"
        headers = {**key("decision"), "If-Match": '"1"'}
        body = {"database_epoch": epoch}
        response = await client.post(direct + "/" + action, json=body, headers=headers)
        assert response.status_code == 200, response.text
        assert (
            await client.post(direct + "/" + action, json=body, headers=headers)
        ).json() == response.json()
        if outcome == "accept":
            entry = (await client.get(direct)).json()
            assert entry["version"] == 2 and entry["basis"]["strength"] == "confirmed_experience"
            prompt = await next_plan("confirmed")
            assert "Confirmed lessons from workspace reports" in prompt and LESSON in prompt
            workspace_path = "/api/v1/workspaces/" + workspace["id"]
            details = await client.get(workspace_path)
            renamed = await client.patch(
                workspace_path,
                headers={**key("rename"), "If-Match": details.headers["etag"]},
                json={"name": "Ferry operations"},
            )
            assert renamed.status_code == 200, renamed.text
            renamed_memory = (await client.get(direct)).json()
            assert renamed_memory["source_available"]
            assert renamed_memory["basis"]["report"]["workspace_name"] == "Ferry operations"
            assert (await client.get("/api/v1/memories/" + identity)).status_code == 404
            stale = await client.post(
                direct + "/confirm", json=body, headers={**headers, **key("stale")}
            )
            assert stale.status_code == 412
            assert (await change(client, task, "detach", epoch, "detach")).status_code == 202
            assert not (await client.get(direct)).json()["source_available"]
            assert LESSON not in await next_plan("withdrawn")
        else:
            assert (await client.get(direct)).status_code == 404
            assert LESSON not in await next_plan("forgotten")
            reported = False
            another = await accepted(client, epoch, f'Inspect "{project}" again.', "new-report")
            (second,) = await dispatched(client, another, 1)
            await wait_status(client, second["run_id"], "succeeded")
            async with asyncio.timeout(8):
                while True:
                    changed = app.state.connections.business.events_committed
                    jobs = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"]
                    results = [
                        j["result"]
                        for j in jobs
                        if j["kind"] == "hyper_experience" and j["status"] == "succeeded"
                    ]
                    if len(results) == 2:
                        break
                    await changed.wait()
            assert len(extracted) == 2 and sorted(r["proposed"] for r in results) == [0, 1]
            assert not (await client.get(ROOT + "/memories")).json()["items"]
    restored = create_app(AppSettings(data_dir=tmp_path), start_executor=False)
    async with restored.router.lifespan_context(restored), open_local(restored) as client:
        page = (await client.get(ROOT + "/memories")).json()["items"]
        if outcome == "accept":
            assert len(page) == 1 and not page[0]["source_available"]
        else:
            assert not page


@pytest.mark.parametrize(
    "case",
    [
        "result",
        "latest_progress",
        "prior_decision",
        "wrong_route",
        "invalid_quote",
        "interrupted_publication",
        "disabled",
    ],
)
async def test_verified_closure_freezes_only_eligible_reports_once(case, tmp_path, monkeypatch):
    project = tmp_path / "guide"
    instruction = f'Write a signed ferry guide in "{project}".'
    formal = submission()
    formal["report"]["acceptance_items"][0].update(
        requirement=instruction, evidence_kind="inspection"
    )
    kind = {"prior_decision": "needs_decision", "latest_progress": "progress"}.get(case, "result")
    replies = iter(
        [
            *(
                [
                    tool_stream(
                        [
                            (
                                "report_to_coordinator",
                                {"kind": "progress", "summary": "An earlier progress update."},
                            )
                        ]
                    )
                ]
                if case == "latest_progress"
                else []
            ),
            tool_stream([("report_to_coordinator", {"kind": kind, "summary": REPORT})]),
            tool_stream([("write_file", {"path": "guide.md", "content": PRIVATE})]),
            tool_stream([("read_file", {"path": "guide.md"})]),
            tool_stream([("submit_verification", formal)]),
            chat_stream(),
        ]
    )
    written, release = asyncio.Event(), asyncio.Event()
    sent = []

    async def reply(body):
        messages = str(body["messages"])
        if "Infer reusable coordination lessons" in messages:
            sent.append(messages)
            response = json_stream(
                {
                    "lessons": [
                        {
                            "quote": PRIVATE if case == "invalid_quote" else "signed manifest",
                            "content": LESSON,
                        }
                    ]
                }
            )
            usage = event(
                {
                    "id": "intent-response",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "test-model",
                    "choices": [],
                    "usage": {"prompt_tokens": 37, "completion_tokens": 15, "total_tokens": 52},
                }
            )
            return response.replace("data: [DONE]", usage + "data: [DONE]")
        if "Analyze the workspace reports" in messages:
            return json_stream(
                {"summary": "Check the manifest.", "next_steps": [], "source_numbers": [1]}
            )
        if "report_id" in messages and not written.is_set():
            written.set()
            await release.wait()
        return next(replies)

    async with dispatch_service(
        tmp_path,
        [{"outcome": "Publish the guide", "workspace_reference": str(project)}],
        source_assignments=[
            dict(input_revision=1, quote=instruction, owner_index=0, participant_indices=[0])
        ],
        main_reply=reply,
        memory=case != "disabled",
    ) as (app, client, *_):
        if case == "interrupted_publication":
            store = app.state.connections.store
            original = store.aput
            failed = False

            async def interrupted(namespace, entry, value, **kwargs):
                nonlocal failed
                if not failed and namespace[-1] == "coordination":
                    failed = True
                    raise OSError("Interrupted candidate publication")
                return await original(namespace, entry, value, **kwargs)

            monkeypatch.setattr(store, "aput", interrupted)
        await register(client, project)
        epoch = await allow_dispatch(client)
        goal = await client.post(
            ROOT + "/objectives",
            headers=key("guide"),
            json={
                "database_epoch": epoch,
                "text": instruction,
                "execution_settings": {"permission_level": "workspace_full"},
            },
        )
        assert goal.status_code == 202, goal.text
        endpoint = f"{ROOT}/objectives/{goal.json()['objective_id']}"
        try:
            await asyncio.wait_for(written.wait(), 8)
            assert (await client.get(endpoint)).json()["closure"] == "open"
            if kind != "needs_decision":
                assert not sent
            if case == "wrong_route":
                settings = await client.get("/api/v1/service/settings")
                patched = await client.patch(
                    "/api/v1/service/settings",
                    headers={**key("other-model"), "If-Match": settings.headers["etag"]},
                    json={
                        "memory": {
                            **settings.json()["memory"],
                            "extraction_model_ref": "second/test-model",
                        }
                    },
                )
                assert patched.status_code == 200, patched.text
        finally:
            release.set()
        async with asyncio.timeout(12):
            while True:
                changed = app.state.connections.business.events_committed
                if (await client.get(endpoint)).json()["closure"] == "completed":
                    break
                await changed.wait()
        async with asyncio.timeout(8):
            while True:
                changed = app.state.connections.business.events_committed
                page = (await client.get("/api/v1/memory-extraction-jobs")).json()["items"]
                jobs = [row for row in page if row["kind"] == "hyper_experience"]
                if case == "disabled" or jobs and jobs[0]["status"] == "succeeded":
                    break
                await changed.wait()
        if case == "disabled":
            assert jobs == [] and sent == []
            return
        assert len(jobs) == 1
        result = jobs[0]["result"]
        assert_design_schema("Job", jobs[0])
        entries = (await client.get(ROOT + "/memories")).json()["items"]
        if case == "wrong_route":
            assert result["reason"] == "permission_denied" and not sent and not entries
        elif case == "invalid_quote":
            assert result["reason"] == "invalid_request" and not entries
        else:
            assert result["proposed"] == 1 and entries[0]["content"] == LESSON
        if sent:
            assert len(sent) == 1 and REPORT in sent[0] and PRIVATE not in sent[0]
            assert "An earlier progress update." not in sent[0]
        if case == "interrupted_publication":
            assert jobs[0]["attempts"] == 2 and result["usage"]["total_tokens"] == 52


@pytest.mark.parametrize(
    "interrupt", [False, True], ids=["uninterrupted", "resume_after_first_passage"]
)
async def test_small_extraction_model_reads_the_entire_report_and_cites_the_last_passage(
    tmp_path, monkeypatch, interrupt
):
    if interrupt:
        from zeekagent.adapters.engines.langgraph.execution.api.job_models import StructuredJobModel
        from zeekagent.domain.coordination_memories import ReportLessons
        from zeekagent.domain.errors import ErrorCode, ServiceError

        generate = StructuredJobModel.generate
        interrupted = False

        async def fail_before_next_passage(self, schema, *args, **kwargs):
            nonlocal interrupted
            if schema is ReportLessons and pieces and not interrupted:
                interrupted = True
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "Interrupted after saving a passage.", 503
                )
            return await generate(self, schema, *args, **kwargs)

        monkeypatch.setattr(StructuredJobModel, "generate", fail_before_next_passage)
    config = document()
    profiles = config["providers"]["first"]["definition"]["model_profiles"]
    profiles.append(
        {
            **profiles[0],
            "name": "compact",
            "context_window_tokens": 2048,
            "max_output_tokens": 128,
            "structured_output": True,
            "tool_calling": True,
        }
    )
    monkeypatch.setattr("tests.api.test_hyperagent_dispatch.document", lambda: config)
    report = "".join(f"Ferry inspection checkpoint {n} recorded.\n" for n in range(460)) + REPORT
    pieces = []
    emitted = False

    async def reply(body):
        nonlocal emitted
        prompt = body["messages"][-1]["content"]
        if "Infer reusable coordination lessons" in prompt:
            assert body["model"] == "compact"
            assert body.get("max_completion_tokens", body.get("max_tokens")) == 128
            part = json.loads(prompt.split("\n", 1)[1])["report"]
            pieces.append(part)
            return json_stream(
                {
                    "lessons": [{"content": LESSON, "quote": "signed manifest"}]
                    if "signed manifest" in part
                    else []
                }
            )
        if "Analyze the workspace reports" in prompt:
            return json_stream(
                {"summary": "Inspect the manifest.", "next_steps": [], "source_numbers": [1]}
            )
        if not emitted:
            emitted = True
            return tool_stream(
                [("report_to_coordinator", {"kind": "needs_decision", "summary": report})]
            )
        return chat_stream()

    project = tmp_path / "ferry"
    async with dispatch_service(
        tmp_path,
        [{"outcome": "Check the ferry", "workspace_reference": str(project)}],
        main_reply=reply,
        memory=True,
    ) as (app, client, *_):
        await register(client, project)
        epoch = await allow_dispatch(client)
        settings = await client.get("/api/v1/service/settings")
        saved = await client.patch(
            "/api/v1/service/settings",
            headers={**key("compact"), "If-Match": settings.headers["etag"]},
            json={"memory": {**settings.json()["memory"], "extraction_model_ref": "first/compact"}},
        )
        assert saved.status_code == 200, saved.text
        await accepted(client, epoch, f'Inspect "{project}".', "large")
        candidate = await preference_matching(app, client, LESSON)
        assert len(pieces) > 1 and "".join(pieces) == report
        basis = candidate["basis"]
        assert report[basis["start_offset"] : basis["end_offset"]] == "signed manifest"
        if interrupt:
            assert interrupted
