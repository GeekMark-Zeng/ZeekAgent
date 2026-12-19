"""Restored queues, source writes and native interrupts cannot resume implicitly."""

import asyncio
import json
from pathlib import Path

import httpx
import httpx2
import pytest

from tests.api.test_events import seed_run
from tests.api.test_operations import register
from tests.api.test_run_execution import wait_status
from tests.integration.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_run_continuation import continuation
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.grants import GrantService
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.config import AppSettings
from zeekagent.domain.approvals import ApprovalDecision
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.jobs import JobResume
from zeekagent.domain.runs import RunInputCreate, TurnCreate
from zeekagent.service.bootstrap import create_app
from zeekagent.service.internal.application.database_maintenance import DatabaseMaintenance


async def restore_and_activate(settings):
    maintenance = DatabaseMaintenance(settings)
    backup = await asyncio.to_thread(maintenance.backup)
    restored = await asyncio.to_thread(maintenance.restore, backup)
    maintenance.activate(restored.report.restore_id, restored.review_digest)
    return restored


async def test_restored_queues_reviews_and_events_do_not_replay_old_authorization(tmp_path):
    settings = AppSettings(data_dir=tmp_path / "data")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        await seed_run(app)
        run = await app.state.runs.claim("old-worker")
        queued = await app.state.runs.create_turn(
            run.session_id,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Queued input"}]}),
            "queued-turn",
        )
        pending = await register(app, run, "approved-not-started")
        approval = await app.state.approvals.request(
            pending.id, high_risk=False, grant_scopes=("session",)
        )
        decision = ApprovalDecision(
            expected_version=approval.request_version,
            action_digest=approval.action_digest,
            decision="approve",
            grant_scope="session",
        )
        approved = await app.state.approvals.decide(
            approval.id, decision, approval.version, "old-decision"
        )
        running = await register(app, run, "in-flight")
        await app.state.operations.record_start(running.id, running.version)
        known = await register(app, run, "completed")
        lease = await app.state.operations.record_start(known.id, known.version)
        known = await app.state.operations.record_result(lease, "succeeded", {"written": True})
        job = await app.state.jobs.enqueue(
            "export", "/tests/export", "export", {}, {}, recovery_policy="restart"
        )
        old_job = await app.state.jobs.get(job.body["job_id"])
        scope = EventScope(run_id=run.id)
        cursor = await app.state.events.start(scope, cursor=None, initial="tail")
        history = await HistoryService(app.state.connections.business).list_messages(
            run.session_id, limit=1, cursor=None, snapshot_cursor=None
        )
        assert history.next_cursor is not None
    restored = await restore_and_activate(settings)
    assert set(restored.report.held_run_ids) == {run.id, queued.body["run_id"]}
    assert restored.report.held_job_ids == [old_job.id]
    assert restored.report.unknown_operation_ids == [running.id]
    assert restored.report.reopened_approval_ids == [approval.id]
    assert restored.report.revoked_grants == 1
    calls = []

    def unexpected(request):
        calls.append(request)
        return httpx2.Response(500)

    app = create_app(settings, model_transport=httpx2.MockTransport(unexpected))
    async with app.router.lifespan_context(app):
        current = await app.state.runs.get(run.id)
        assert current.status == "recovery_required"
        assert (await app.state.runs.get(queued.body["run_id"])).status == "recovery_required"
        assert (await app.state.jobs.get(old_job.id)).status == "recovery_required"
        assert await app.state.runs.claim("new-worker") is None
        assert await app.state.jobs.claim_next({"export"}) is None
        assert not calls
        assert (await app.state.operations.get(running.id)).status == "unknown"
        assert await app.state.operations.get(known.id) == known
        renewed = await app.state.approvals.get(approval.id)
        assert renewed.status == "pending"
        assert renewed.request_version == approval.request_version
        assert renewed.version > approved.body["approval"]["version"]
        assert current.pending_approval_ids == [approval.id]
        grant = await GrantService(app.state.connections.business).get(approved.body["grant_id"])
        assert grant.revoked_at is not None
        with pytest.raises(ServiceError) as stale:
            await app.state.approvals.decide(
                approval.id, decision, approval.version, "old-decision"
            )
        assert stale.value.code == ErrorCode.VERSION_CONFLICT
        with pytest.raises(ServiceError) as stale_job:
            await app.state.jobs.resume(
                old_job.id,
                JobResume(expected_version=old_job.version),
                old_job.version,
                "old-resume",
            )
        assert stale_job.value.code == ErrorCode.VERSION_CONFLICT
        with pytest.raises(ServiceError) as expired:
            await app.state.events.start(scope, cursor=cursor, initial="replay")
        assert expired.value.code == ErrorCode.EVENT_CURSOR_EXPIRED
        with pytest.raises(ServiceError) as page:
            await HistoryService(app.state.connections.business).list_messages(
                run.session_id, limit=1, cursor=history.next_cursor, snapshot_cursor=None
            )
        assert page.value.status_code == 410
        current_history = await HistoryService(app.state.connections.business).list_messages(
            run.session_id, limit=50, cursor=None, snapshot_cursor=None
        )
        assert [item["content_blocks"][0]["text"] for item in current_history.items] == [
            "Explain this.",
            "Queued input",
        ]


@pytest.mark.parametrize("saved_answer", [False, True])
async def test_restored_native_question_stays_held_until_explicit_resume(execution, saved_answer):
    runs, driver, session, requests, *_ = execution
    credentials = driver.factory_builder(driver.policy.authorize).credentials

    def respond(request):
        payload = json.loads(request.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            from tests.runtime.test_intent_pipeline import decision, json_stream

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(decision("question")),
            )
        requests.append(payload)
        content = (
            tool_stream([("ask_user", {"prompt": "Continue?"})])
            if len(requests) == 1
            else chat_stream()
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    current = await runs.get(run.id)
    assert current.status == "waiting_input"
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    answer = RunInputCreate(
        kind="answer",
        question_id=questions.items[0]["id"],
        expected_generation=current.generation,
        input={"content_blocks": [{"type": "text", "text": "Reviewed and continue"}]},
    )
    if saved_answer:
        await RunInputService(runs.database).submit(run.id, answer, current.version, "answer")
        assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await driver.connections.close()
    await restore_and_activate(driver.settings)
    app = create_app(driver.settings, model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        current = await app.state.runs.get(run.id)
        assert current.status == "recovery_required"
        assert current.checkpoint_sync == "confirmed"
        assert len(requests) == 1
        assert await app.state.runs.claim("cannot-autoclaim") is None
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            if not saved_answer:
                response = await client.post(
                    f"/api/v1/runs/{run.id}/inputs",
                    headers={"If-Match": f'"{current.version}"', "Idempotency-Key": "fresh-answer"},
                    json=answer.model_dump(mode="json"),
                )
                assert response.status_code == 202, response.text
                current = await app.state.runs.get(run.id)
                assert current.status == "recovery_required"
                assert await app.state.runs.claim("answer-cannot-autoclaim") is None
            response = await client.post(
                f"/api/v1/runs/{run.id}/resume",
                headers={"If-Match": f'"{current.version}"', "Idempotency-Key": "explicit-resume"},
                json=continuation(current).model_dump(mode="json"),
            )
            assert response.status_code == 202, response.text
            await wait_status(client, run.id, {"succeeded", "failed", "paused"}, timeout_seconds=10)
        assert (await app.state.runs.get(run.id)).status == "succeeded"
        assert len(requests) == 2
        assert "Reviewed and continue" in str(requests[-1]["messages"])


async def test_restored_prepared_configuration_write_does_not_modify_current_files(
    tmp_path, monkeypatch
):
    settings = AppSettings(data_dir=tmp_path / "data")
    app = create_app(settings, start_executor=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app, raise_app_exceptions=False),
            base_url="http://127.0.0.1:8765",
        ) as client:
            initial = await client.get("/api/v1/service/settings")

            async def interrupted(*args):
                raise OSError("Interrupted before configuration replacement")

            with monkeypatch.context() as patch:
                patch.setattr(app.state.settings_service.mutations, "apply", interrupted)
                response = await client.patch(
                    "/api/v1/service/settings",
                    headers={
                        "If-Match": initial.headers["ETag"],
                        "Idempotency-Key": "old-settings",
                    },
                    json={"default_model_ref": "old/model"},
                )
            assert response.status_code == 500
            assert len(await app.state.settings_service.mutations.pending()) == 1
    path = settings.data_dir / "config.yaml"
    assert not path.exists()
    report = await restore_and_activate(settings)
    assert len(report.report.blocked_configuration_writes) == 1
    blocked = report.report.blocked_configuration_writes[0]
    assert Path(blocked.path) == path
    assert blocked.base_digest == "missing"
    restored = create_app(settings, start_executor=False)
    async with restored.router.lifespan_context(restored):
        assert not path.exists()
        assert await restored.state.settings_service.mutations.pending() == []
