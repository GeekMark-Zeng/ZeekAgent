"""Native file reviews preserve the exact proposal and gate the actual effect."""

import asyncio
import json
from contextlib import asynccontextmanager
from time import perf_counter

import httpx
import httpx2
import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_working_copies import create_session
from tests.integration.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.service.bootstrap import create_app


@asynccontextmanager
async def reviewed_service(tmp_path, proposals=None, *, park_second=False):
    proposals = proposals or [("write_file", {"path": "new.txt", "content": "reviewed content"})]
    external = tmp_path / "external"
    external.mkdir()
    proposals = [
        (name, {**arguments, "path": str(external / arguments["path"])})
        for name, arguments in proposals
    ]
    data = tmp_path / "core"
    data.mkdir()
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    document = {
        "settings": {
            "default_model_ref": "test/test-model",
        },
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    config = data / "config.yaml"
    config.write_text(json.dumps(document))
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if park_second and len(requests) == 2:
            content = tool_stream([("ask_user", {"prompt": "Which stock period?"})])
        else:
            content = tool_stream(proposals) if len(requests) == 1 else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    root = tmp_path / "project"
    root.mkdir()
    app = create_app(
        AppSettings(data_dir=data, pipeline={"verification": {"enabled": False}}),
        model_transport=httpx2.MockTransport(respond),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            response, _ = await create_session(client, root)
            session = response.json()
            current = await client.get(f"/api/v1/sessions/{session['id']}")
            changed = await client.patch(
                f"/api/v1/sessions/{session['id']}",
                json={"permission_level": "workspace_full"},
                headers={"If-Match": current.headers["ETag"]},
            )
            assert changed.status_code == 200
            accepted = (await create_turn(client, session["id"], "write")).json()
            run = await wait_status(
                client, accepted["run_id"], {"waiting_approval", "failed", "succeeded"}
            )
            assert run["status"] == "waiting_approval", run
            approvals = (await client.get(f"/api/v1/approvals?run_id={run['id']}")).json()["items"]
            assert len(approvals) == len(proposals)
            approval = next(
                value
                for value in approvals
                if value["normalized_action"]["arguments"]["path"] == proposals[0][1]["path"]
            )
            target = external / "new.txt"
            assert not target.exists()
            assert approval["normalized_action"]["arguments"]["content"] == "reviewed content"
            yield app, client, run, approval, target, requests, config, document


@pytest.fixture
async def reviewed(tmp_path):
    async with reviewed_service(tmp_path) as value:
        yield value


@pytest.fixture
async def independent_review(tmp_path):
    async with reviewed_service(tmp_path, park_second=True) as value:
        yield value


async def decide(client, approval, decision):
    return await client.post(
        f"/api/v1/approvals/{approval['id']}/decisions",
        headers={"If-Match": f'"{approval["version"]}"', "Idempotency-Key": "decision"},
        json={
            "expected_version": approval["request_version"],
            "action_digest": approval["action_digest"],
            "decision": decision,
            "grant_scope": "none",
        },
    )


async def confirm_admission(client, response):
    from tests.api.contracts import assert_design_schema
    from tests.api.test_session_starts import wait_job

    decision = response.json()
    assert_design_schema("ApprovalDecisionResult", decision)
    approval = decision["approval"]
    assert decision["resume_queued"] is False
    job = await wait_job(client, approval["continuation_job_id"])
    assert_design_schema("Job", job)
    assert job["status"] == "succeeded", job["diagnostics"]
    receipt = job["result"]
    assert (
        receipt["run_id"],
        receipt["generation"],
        receipt["approval_id"],
        receipt["approval_version"],
    ) == (
        approval["run_id"],
        approval["generation"],
        approval["id"],
        approval["version"],
    )


@pytest.mark.parametrize("admitted_before_restart", [False, True])
async def test_restarting_between_decision_and_job_completion_reuses_the_same_review(
    tmp_path, admitted_before_restart
):
    from zeekagent.adapters.engines.langgraph.agent.api.run_continuations import (
        RunContinuationService,
        prepare_review,
    )

    async with reviewed_service(tmp_path) as (app, client, run, approval, target, *_):
        await app.state.job_dispatcher.stop()
        await app.state.dispatcher.stop()
        accepted = await decide(client, approval, "approve")
        assert accepted.status_code == 200
        job_id = accepted.json()["approval"]["continuation_job_id"]
        if admitted_before_restart:
            lease = await app.state.jobs.claim_next({"approval_continuation"})
            assert lease.job.id == job_id
            service = RunContinuationService(app.state.runs, app.state.connections.saver)
            receipt = await prepare_review(service, lease)
            assert receipt.approval_id == approval["id"]
        assert not target.exists()
    calls = []

    def respond(request):
        calls.append(request.url.host)
        return httpx2.Response(
            200, content=chat_stream().encode(), headers={"Content-Type": "text/event-stream"}
        )

    reopened = create_app(
        AppSettings(data_dir=tmp_path / "core"), model_transport=httpx2.MockTransport(respond)
    )
    async with (
        reopened.router.lifespan_context(reopened),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(reopened), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        replay = await decide(client, approval, "approve")
        assert replay.json() == accepted.json()
        await confirm_admission(client, replay)
        final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
        assert final["status"] == "succeeded" and final["generation"] == run["generation"]
        assert target.read_text() == "reviewed content" and len(calls) == 1
        from sqlalchemy import select

        from zeekagent.adapters.storage.api.job_tables import jobs

        async with reopened.state.connections.business.engine.connect() as conn:
            assert list(
                await conn.scalars(
                    select(jobs.c.id).where(
                        jobs.c.run_id == run["id"],
                        jobs.c.kind == "approval_continuation",
                    )
                )
            ) == [job_id]


async def test_stopping_before_review_verification_keeps_the_decision_without_executing_it(
    reviewed, monkeypatch
):
    from tests.api.test_session_starts import wait_job

    app, client, run, approval, target, *_ = reviewed
    saver = app.state.connections.saver
    original = saver.aget_tuple
    started, release = asyncio.Event(), asyncio.Event()

    async def hold(config):
        if (
            config.get("configurable", {}).get("checkpoint_id")
            == run["checkpoint_ref"]["checkpoint_id"]
        ):
            started.set()
            await release.wait()
        return await original(config)

    monkeypatch.setattr(saver, "aget_tuple", hold)
    try:
        recorded = await decide(client, approval, "approve")
        assert recorded.status_code == 200 and not recorded.json()["resume_queued"]
        await asyncio.wait_for(started.wait(), 3)
        path = f"/api/v1/runs/{run['id']}"
        current = await client.get(path)
        cancelled = await client.post(
            path + "/cancel",
            json={
                "expected_version": current.json()["version"],
                "expected_generation": run["generation"],
            },
            headers={
                "If-Match": current.headers["etag"],
                "Idempotency-Key": "stop-during-verification",
            },
        )
        assert cancelled.status_code == 202, cancelled.text
    finally:
        release.set()
    job = await wait_job(
        client,
        recorded.json()["approval"]["continuation_job_id"],
        states=("failed", "cancelled", "recovery_required", "succeeded"),
    )
    assert job["status"] in {"failed", "cancelled", "recovery_required"} and not target.exists()
    assert (await client.get(f"/api/v1/approvals/{approval['id']}")).json()["status"] == "approved"


async def test_backup_restore_reopens_an_unexecuted_decision_and_holds_its_old_continuation(
    tmp_path,
):
    from tests.runtime.test_restored_execution import restore_and_activate

    async with reviewed_service(tmp_path) as (app, client, run, approval, target, *_):
        await app.state.job_dispatcher.stop()
        recorded = await decide(client, approval, "approve")
        assert recorded.status_code == 200
        job_id = recorded.json()["approval"]["continuation_job_id"]
    settings = AppSettings(data_dir=tmp_path / "core")
    restored = await restore_and_activate(settings)
    assert (
        job_id in restored.report.held_job_ids
        and approval["id"] in restored.report.reopened_approval_ids
    )
    calls = []

    def unexpected(request):
        calls.append(request.url.host)
        return httpx2.Response(500)

    reopened = create_app(settings, model_transport=httpx2.MockTransport(unexpected))
    async with (
        reopened.router.lifespan_context(reopened),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(reopened), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        fresh = (await client.get("/api/v1/approvals/" + approval["id"])).json()
        assert fresh["status"] == "pending" and fresh["version"] > approval["version"]
        assert "continuation_job_id" not in fresh
        assert (await decide(client, approval, "approve")).status_code == 412
        assert (await client.get("/api/v1/jobs/" + job_id)).json()["status"] == "recovery_required"
        assert (await client.get("/api/v1/runs/" + run["id"])).json()[
            "status"
        ] == "recovery_required"
        assert not calls and not target.exists()


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_review_checkpoint_read_allows_an_unrelated_workspace_stop(
    independent_review, tmp_path, monkeypatch, record_property, decision
):
    app, client, run, approval, target, *_ = independent_review
    folder = tmp_path / "independent"
    folder.mkdir()
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(folder)},
        headers={"Idempotency-Key": "independent-workspace"},
    )
    session = await seed_session(
        client,
        json={"workspace_id": workspace.json()["id"], "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "independent-session"},
    )
    turn = await create_turn(client, session.json()["id"], "park", "Hi")
    other = await wait_status(client, turn.json()["run_id"], {"waiting_input", "failed"})
    assert other["status"] == "waiting_input"
    saver = app.state.connections.saver
    read_checkpoint = saver.aget_tuple
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_read(config):
        if (
            config.get("configurable", {}).get("checkpoint_id")
            == run["checkpoint_ref"]["checkpoint_id"]
        ):
            started.set()
            await release.wait()
        return await read_checkpoint(config)

    monkeypatch.setattr(saver, "aget_tuple", slow_read)

    async def record_decision():
        start = perf_counter()
        response = await decide(client, approval, decision)
        record_property("decision_ms", round((perf_counter() - start) * 1000, 2))
        return response

    decision_task = asyncio.create_task(record_decision())
    try:
        await asyncio.wait_for(started.wait(), 3)
        async with asyncio.timeout(2):
            saved = await asyncio.shield(decision_task)
            assert saved.status_code == 200 and not saved.json()["resume_queued"]
            job_id = saved.json()["approval"]["continuation_job_id"]
            assert (await client.get("/api/v1/jobs/" + job_id)).json()["status"] in {
                "queued",
                "running",
            }
            before_stop = perf_counter()
            stopped = await client.post(
                f"/api/v1/runs/{other['id']}/cancel",
                json={
                    "expected_version": other["version"],
                    "expected_generation": other["generation"],
                },
                headers={
                    "Idempotency-Key": "independent-stop",
                    "If-Match": f'"{other["version"]}"',
                },
            )
            record_property("stop_ms", round((perf_counter() - before_stop) * 1000, 2))
        assert stopped.status_code == 202, stopped.text
        assert not target.exists()
        assert (await wait_status(client, other["id"], {"cancelled", "failed"}))[
            "status"
        ] == "cancelled"
    finally:
        release.set()
        decided = await decision_task
    assert decided.status_code == 200
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded" and target.exists() == (decision == "approve")
    if decision == "approve":
        assert target.read_text() == "reviewed content"


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_review_resumes_once_and_only_approval_writes(reviewed, decision):
    app, client, run, approval, target, requests, *_ = reviewed
    operation = await app.state.operations.get(approval["operation_id"])
    assert operation.status == "not_started"
    response = await decide(client, approval, decision)
    assert response.status_code == 200, response.text
    await confirm_admission(client, response)
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert final["generation"] == run["generation"]
    assert (await decide(client, approval, decision)).json() == response.json()
    assert len(requests) == 2
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    operation = await app.state.operations.get(approval["operation_id"])
    if decision == "approve":
        assert target.read_text() == "reviewed content"
        assert operation.status == "succeeded"
        assert json.loads(tool["content"])["operation_id"] == operation.id
    else:
        assert not target.exists()
        assert operation.status == "not_started"
        assert tool["content"] == "The user did not approve this operation."
    assert final["pending_approval_ids"] == []


@pytest.mark.parametrize("change", ["target", "permission"])
async def test_approval_cannot_override_changed_target_or_live_hard_limit(reviewed, change):
    _, client, run, approval, target, requests, config, document = reviewed
    if change == "target":
        target.write_text("user content")
    else:
        session_path = f"/api/v1/sessions/{run['session_id']}"
        current = await client.get(session_path)
        changed = await client.patch(
            session_path,
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": current.headers["ETag"]},
        )
        assert changed.status_code == 200
    response = await decide(client, approval, "approve")
    assert response.status_code == 200, response.text
    await confirm_admission(client, response)
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert len(requests) == 2
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    if change == "target":
        assert "without expected_digest only creates new files" in tool["content"]
        assert target.read_text() == "user content"
    else:
        assert "workspace bound" in tool["content"]
        assert not target.exists()


async def test_rejected_proposal_stays_rejected_after_automatic_scope_expands(reviewed):
    _, client, run, approval, target, requests, config, document = reviewed
    session_path = f"/api/v1/sessions/{run['session_id']}"
    current = await client.get(session_path)
    changed = await client.patch(
        session_path,
        json={"permission_level": "full"},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert changed.status_code == 200
    response = await decide(client, approval, "reject")
    assert response.status_code == 200, response.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded"
    assert not target.exists()
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert tool["content"] == "The user did not approve this operation."
