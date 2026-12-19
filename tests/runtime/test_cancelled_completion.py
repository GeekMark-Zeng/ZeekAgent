"""Explicit checkpoint recovery may finish saved work after a cancelled closing response."""

import asyncio
import json

import pytest
from langchain.agents.middleware import AgentMiddleware

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import messages, tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_run_continuation import continuation
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
    RunCollectionService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
    RunContinuationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import RunCancel, RunInputCreate


async def cancelled_answer(execution, monkeypatch, tmp_path, answer):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    blocked = asyncio.Event()
    requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        requests.append(payload)
        if len(requests) == 1:
            return tool_stream([("write_file", {"path": "saved.txt", "content": "saved work"})])
        if len(requests) == 2:
            return tool_stream([("ask_user", {"prompt": "Finish or continue?"})])
        if len(requests) == 3:
            blocked.set()
            await asyncio.Event().wait()
        return chat_stream()

    transport(execution, respond)

    async def no_completion(*args, **kwargs):
        return None

    # Reproduce a retained checkpoint from before explicit completion enforcement.
    with monkeypatch.context() as original_runtime:
        original_runtime.setattr(
            "zeekagent.adapters.engines.langgraph.execution.api.user_decisions.UserDecisionMiddleware",
            lambda *args: AgentMiddleware(),
        )
        original_runtime.setattr(
            "zeekagent.adapters.engines.langgraph.execution.api.user_decisions.latest_completion",
            no_completion,
        )
        initial = await accept(runs, session)
        await driver.execute(await runs.claim("ask"))
        waiting = await runs.get(initial.id)
        assert waiting.status == "waiting_input"
        questions = await RunCollectionService(runs.database).page(
            initial.id, "questions", limit=50, cursor=None, snapshot_cursor=None
        )
        await RunInputService(runs.database).submit(
            waiting.id,
            RunInputCreate(
                kind="answer",
                question_id=questions.items[0]["id"],
                expected_generation=waiting.generation,
                input={"content_blocks": [{"type": "text", "text": answer}]},
            ),
            waiting.version,
            "answer",
        )
        assert await RunContinuationService(runs, driver.connections.saver).queue_answered(
            initial.id
        )
        work = asyncio.create_task(driver.execute(await runs.claim("answer")))
        try:
            async with asyncio.timeout(10):
                await blocked.wait()
                current = await runs.get(initial.id)
                await runs.cancel(
                    current.id,
                    RunCancel(
                        expected_version=current.version, expected_generation=current.generation
                    ),
                    current.version,
                    "stop",
                )
                await work
        finally:
            if not work.done():
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
    cancelled = await runs.get(initial.id)
    assert cancelled.status == "cancelled"
    assert cancelled.checkpoint_sync == "confirmed"
    return cancelled, root, requests


async def test_cancelled_closing_resumes_latest_checkpoint_without_repeating_work(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    answer = "\u5148\u8fd9\u6837\u7ed3\u675f\u5427"
    cancelled, root, requests = await cancelled_answer(execution, monkeypatch, tmp_path, answer)
    prior = await messages(runs, cancelled.session_id)
    prior_effects = await effect_rows(runs, cancelled.id)
    service = RunContinuationService(runs, driver.connections.saver)
    assert not await service.queue_answered(cancelled.id)
    request = continuation(cancelled)
    result = await service.resume(cancelled.id, request, cancelled.version, "close-saved-work")
    assert (
        await service.resume(cancelled.id, request, cancelled.version, "close-saved-work") == result
    )
    await driver.execute(await runs.claim("close"))
    final = await runs.get(cancelled.id)
    assert final.status == "succeeded"
    verification = next(phase for phase in final.phases if phase.phase == "verify")
    assert verification.status == "skipped"
    assert "user ended the task" in verification.reason
    assert (final.id, final.thread_id, final.generation, final.development_id) == (
        cancelled.id,
        cancelled.thread_id,
        cancelled.generation,
        cancelled.development_id,
    )
    assert (root / "saved.txt").read_text() == "saved work"
    assert len(prior_effects) == 1
    assert await effect_rows(runs, final.id) == prior_effects
    history = await messages(runs, final.session_id)
    assert {row["id"] for row in prior} <= {row["id"] for row in history}
    assert len(requests) == 4
    assert not requests[-1].get("tools")
    assert any(
        message["role"] == "user" and answer in json.dumps(message["content"], ensure_ascii=False)
        for message in requests[-1]["messages"]
    )


async def test_cancelled_run_requires_explicit_resume_and_keeps_completed_effects(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    cancelled, root, requests = await cancelled_answer(
        execution, monkeypatch, tmp_path, "Continue improving the game."
    )
    service = RunContinuationService(runs, driver.connections.saver)
    assert not await service.queue_answered(cancelled.id)
    assert await runs.claim("no-automatic-restart") is None
    assert len(requests) == 3
    prior = await effect_rows(runs, cancelled.id)
    request = continuation(cancelled)
    accepted = await service.resume(cancelled.id, request, cancelled.version, "explicit-continue")
    assert (
        await service.resume(cancelled.id, request, cancelled.version, "explicit-continue")
        == accepted
    )
    await driver.execute(await runs.claim("explicitly-resumed"))
    final = await runs.get(cancelled.id)
    assert final.status == "succeeded"
    assert (final.id, final.thread_id, final.generation) == (
        cancelled.id,
        cancelled.thread_id,
        cancelled.generation,
    )
    assert (root / "saved.txt").read_text() == "saved work"
    assert await effect_rows(runs, final.id) == prior
    assert len(requests) == 4


async def test_cancelled_checkpoint_cannot_overwrite_edits_after_stop(
    execution, monkeypatch, tmp_path
):
    runs, driver, *_ = execution
    cancelled, root, requests = await cancelled_answer(
        execution, monkeypatch, tmp_path, "Continue improving the game."
    )
    (root / "saved.txt").write_text("new user work")
    with pytest.raises(ServiceError) as failure:
        await RunContinuationService(runs, driver.connections.saver).resume(
            cancelled.id, continuation(cancelled), cancelled.version, "changed-after-stop"
        )
    assert failure.value.details["reason"] == "continuation_files_changed"
    assert (await runs.get(cancelled.id)).status == "cancelled"
    assert (root / "saved.txt").read_text() == "new user work"
    assert len(requests) == 3
