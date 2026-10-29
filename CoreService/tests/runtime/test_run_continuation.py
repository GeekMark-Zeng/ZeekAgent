"""Native checkpoint continuation preserves prior effects and durable execution identity."""

import json
from pathlib import Path

import httpx2
import pytest
from langchain.agents.middleware import ModelRetryMiddleware

from tests.integrations.test_models import chat_stream
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import messages, tool_stream, workspace_session
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import RunInputCreate
from zeekagent.modules.agent.internal.application.run_continuations import RunContinuationService
from zeekagent.modules.capabilities.models.internal.integrations.models import (
    ModelFactory,
    transient_model_error,
)
from zeekagent.modules.execution.internal.application.run_inputs import RunInputService
from zeekagent.modules.storage.internal.application.contexts import ContextService


def fail_then_resume(execution, monkeypatch, *, write=False):
    runs, driver, _, requests, *_ = execution
    credentials = driver.factory_builder(driver.policy.authorize).credentials
    state = {"fail": True}

    def respond(request):
        requests.append(json.loads(request.content))
        if write and len(requests) == 1:
            body = tool_stream(
                [("write_file", {"path": "generated.txt", "content": "first effect"})]
            )
        elif state["fail"]:
            return httpx2.Response(
                state.get("error_status", 500),
                json={"error": {"message": "Provider failure", "type": "server_error"}},
            )
        else:
            from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering

            body = (
                json_stream(with_steering(requests[-1], decision("question")))
                if "task_constraint" in json.dumps(requests[-1].get("response_format", {}))
                else chat_stream()
            )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=body.encode()
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        credentials, authorize, transport=httpx2.MockTransport(respond)
    )
    monkeypatch.setattr(
        "zeekagent.modules.agent.internal.runtime.driver.model_retry_middleware",
        lambda: ModelRetryMiddleware(
            max_retries=0, retry_on=transient_model_error, on_failure="error"
        ),
    )
    return state


def continuation(run):
    return RunResume(
        expected_version=run.version,
        expected_generation=run.generation,
        action="continue",
        checkpoint_ref=run.checkpoint_ref,
    )


async def test_resumed_failure_retains_latest_reason_in_run_and_snapshot(execution, monkeypatch):
    from zeekagent.modules.agent.internal.application.run_snapshots import RunSnapshotService

    runs, driver, session, *_ = execution
    state = fail_then_resume(execution, monkeypatch)
    initial = await accept(runs, session)
    await driver.execute(await runs.claim("first-failure"))
    paused = await runs.get(initial.id)
    assert paused.status == "paused"
    assert "server error" in paused.model_dump().get("reason", "")
    state["error_status"] = 400
    await RunContinuationService(runs, driver.connections.saver).resume(
        paused.id, continuation(paused), paused.version, "resume-before-invalid-request"
    )
    await driver.execute(await runs.claim("second-failure"))
    final = await runs.get(initial.id)
    assert final.status == "failed"
    expected = "The provider rejected the request parameters."
    assert expected in final.reason
    snapshot = await RunSnapshotService(runs.database).capture(final.id)
    assert snapshot.run.reason == final.reason
    assert final.phases[-1].reason == final.reason


@pytest.mark.parametrize("write", [False, True])
async def test_resume_continues_same_run_and_does_not_repeat_successful_write(
    execution, tmp_path, monkeypatch, write
):
    runs, driver, session, requests, *_ = execution
    if write:
        session = await workspace_session(execution, tmp_path / "project")
    state = fail_then_resume(execution, monkeypatch, write=write)
    initial = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    paused = await runs.get(initial.id)
    assert paused.status == "paused"
    prior = await messages(runs, session)
    if write:
        copy, _, _ = await services(execution, session)
        target = Path(copy.root_path) / "generated.txt"
        assert target.read_text() == "first effect"
        target.write_text("user edit after effect")
    service = RunContinuationService(runs, driver.connections.saver)
    body = continuation(paused)
    result = await service.resume(paused.id, body, paused.version, "resume")
    assert result.body["run_id"] == initial.id
    assert await service.resume(paused.id, body, paused.version, "resume") == result
    assert await runs.claim("excluded", (paused.id,)) is None
    state["fail"] = False
    await driver.execute(await runs.claim("resumed"))
    final = await runs.get(initial.id)
    assert final.status == "succeeded"
    assert final.generation == initial.generation
    if write:
        assert target.read_text() == "user edit after effect"
        assert len(await effect_rows(runs, initial.id)) == 1
        assert any(item["role"] == "tool" for item in requests[-1]["messages"])
        context = await ContextService(runs.database).get(session_id=session)
        assert {
            item["id"]
            for item in prior
            if item["role"] in {"user", "assistant", "tool"}
            and item["status"] == "completed"
            and item["content_blocks"]
        } <= set(context.message_ids)
    after = await messages(runs, session)
    assert {item["id"] for item in prior} <= {item["id"] for item in after}
    assert after[-1]["content_blocks"][0]["text"] == "Hello"


async def test_resume_rejects_stale_checkpoint_and_duplicate_pending_request(
    execution, monkeypatch
):
    runs, driver, session, *_ = execution
    fail_then_resume(execution, monkeypatch)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    run = await runs.get(run.id)
    service = RunContinuationService(runs, driver.connections.saver)
    body = continuation(run)
    wrong = body.model_copy(
        update={
            "checkpoint_ref": body.checkpoint_ref.model_copy(update={"thread_id": "another-thread"})
        }
    )
    with pytest.raises(ServiceError) as error:
        await service.resume(run.id, wrong, run.version, "wrong")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    await service.resume(run.id, body, run.version, "first")
    current = await runs.get(run.id)
    with pytest.raises(ServiceError) as error:
        await service.resume(run.id, continuation(current), current.version, "duplicate")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_paused_run_accepts_steering_when_explicitly_continued(execution, monkeypatch):
    runs, driver, session, requests, *_ = execution
    state = fail_then_resume(execution, monkeypatch)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    run = await runs.get(run.id)
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="steer",
            expected_generation=run.generation,
            input={
                "content_blocks": [
                    {"type": "text", "text": "Continue with the revised requirement."}
                ]
            },
        ),
        run.version,
        "steer",
    )
    current = await runs.get(run.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        run.id,
        continuation(current),
        current.version,
        "continue",
    )
    state["fail"] = False
    await driver.execute(await runs.claim("resumed"))
    final = await runs.get(run.id)
    assert final.status == "succeeded"
    assert final.generation == run.generation
    assert "revised requirement" in json.dumps(requests[-1]["messages"])
