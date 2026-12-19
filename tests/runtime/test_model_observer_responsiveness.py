"""Request auditing must keep the event loop available for status, steering, and cancellation."""

import asyncio
import threading
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_model_registration_rolls_back_attempt_input_and_stream_together(
    app, observed, monkeypatch
):
    run, observer, _ = observed
    open_stream = observer.streams.open

    async def fail_on_open(*args, **kwargs):
        await open_stream(*args, **kwargs)
        raise OSError("Could not finish stream registration")

    monkeypatch.setattr(observer.streams, "open", fail_on_open)
    with pytest.raises(OSError, match="Could not finish"):
        await observer.on_chat_model_start(
            {}, [[HumanMessage(content="Inspect recorded evidence.")]], run_id=uuid4()
        )

    page = await ExecutionReads(observer.journal.database).page(
        run.id, "attempts", limit=10, cursor=None, snapshot_cursor=None
    )
    assert not page.items
    assert not (await observer.contexts.history(run.session_id)).items
    assert not await assistant_messages(app, run)


async def test_report_correction_activity_is_scoped_to_the_observed_request(observed):
    from zeekagent.ports.api.observations import report_correction

    run, observer, projection = observed
    try:
        expected = {}
        for correcting in (True, False):
            request_id = uuid4()
            marker = report_correction.set(True) if correcting else None
            try:
                await observer.on_chat_model_start(
                    {}, [[HumanMessage(content="Review the claim.")]], run_id=request_id
                )
            finally:
                if marker is not None:
                    report_correction.reset(marker)
            expected[observer.calls[str(request_id)].attempt_id] = (
                "report_correction" if correcting else "agent"
            )
            await observer.on_llm_end(completed_result(), run_id=request_id)
            await projection.settle_completed()
        contexts = (await observer.contexts.history(run.session_id)).items
        assert {
            ctx.attempt_id: value.details["activity"]
            for ctx in contexts
            for value in ctx.diagnostics
            if value.code == "context_token_estimate"
        } == expected
    finally:
        await projection.finalize(cancelled=True)


async def test_model_usage_rolls_back_with_attempt_completion(app, observed, monkeypatch):
    run, observer, projection = observed
    native_id = uuid4()
    await observer.on_chat_model_start(
        {}, [[HumanMessage(content="Inspect recorded evidence.")]], run_id=native_id
    )
    update_usage = observer.contexts.usage

    async def fail_on_usage(*args, **kwargs):
        await update_usage(*args, **kwargs)
        raise OSError("Could not finish usage publication")

    monkeypatch.setattr(observer.contexts, "usage", fail_on_usage)
    response = completed_result()
    try:
        with pytest.raises(OSError, match="Could not finish"):
            await observer.on_llm_end(response, run_id=native_id)
        page = await ExecutionReads(observer.journal.database).page(
            run.id, "attempts", limit=10, cursor=None, snapshot_cursor=None
        )
        assert [item["status"] for item in page.items] == ["running"]
        assert (await app.state.runs.get(run.id)).usage.total_tokens is None
        context = (await observer.contexts.history(run.session_id)).items[0]
        assert context.usage.total_tokens is None
    finally:
        await projection.finalize(cancelled=True)


async def test_settled_model_output_remains_readable_during_a_write(app, observed):
    run, observer, projection = observed
    native_id = uuid4()
    await observer.on_chat_model_start(
        {}, [[HumanMessage(content="Summarize the findings.")]], run_id=native_id
    )
    await observer.on_llm_end(completed_result(), run_id=native_id)
    await projection.settle_completed()
    assert len(observer.message_sources) == 1
    async with occupied_writer(app), asyncio.timeout(2):
        await projection.settle_completed()
    source = observer.message_sources[0]
    messages = await assistant_messages(app, run)
    assert len(messages) == 1
    assert (source.id, source.version, source.digest) == (
        messages[0]["id"],
        messages[0]["version"],
        messages[0]["content_digest"],
    )
    assert messages[0]["status"] == "completed"


def completed_result():
    return LLMResult(
        generations=[
            [
                ChatGeneration(
                    message=AIMessage(
                        id="observed-answer",
                        content="Evidence checked.",
                        usage_metadata={"input_tokens": 12, "output_tokens": 8, "total_tokens": 20},
                    )
                ),
            ]
        ]
    )


async def test_cancel_during_model_attempt_registration_settles_the_committed_attempt(
    observed, monkeypatch
):
    run, observer, projection = observed
    committed, release = asyncio.Event(), asyncio.Event()
    begin = observer.journal.begin_attempt

    async def pause_after_commit(*args, **kwargs):
        attempt = await begin(*args, **kwargs)
        committed.set()
        await release.wait()
        return attempt

    monkeypatch.setattr(observer.journal, "begin_attempt", pause_after_commit)
    registration = asyncio.create_task(
        observer.on_chat_model_start(
            {}, [[HumanMessage(content="Inspect the report.")]], run_id=uuid4()
        )
    )
    try:
        await asyncio.wait_for(committed.wait(), 2)
        registration.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await registration
    finally:
        release.set()
        await asyncio.gather(registration, return_exceptions=True)
        await projection.finalize(cancelled=True)
    closed = await observer.journal.finish_invocation(observer.invocation_id, "cancelled")
    assert closed.status == "cancelled"
    page = await ExecutionReads(observer.journal.database).page(
        run.id, "attempts", limit=10, cursor=None, snapshot_cursor=None
    )
    assert [(item["kind"], item["status"]) for item in page.items] == [("model", "cancelled")]


@pytest.mark.parametrize("stage", ["estimate_input", "content_digest"])
async def test_request_audit_allows_concurrent_work_while_processing_input(
    app, observed, monkeypatch, stage
):
    import zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer as module

    _, observer, _ = observed
    original = getattr(module, stage)
    entered = asyncio.Event()
    released = threading.Event()
    loop = asyncio.get_running_loop()

    def slow_input_work(*args, **kwargs):
        loop.call_soon_threadsafe(entered.set)
        if not released.wait(1):
            raise AssertionError("Request auditing prevented concurrent event-loop work")
        return original(*args, **kwargs)

    async def concurrent_status_work():
        await entered.wait()
        released.set()

    monkeypatch.setattr(module, stage, slow_input_work)
    status_work = asyncio.create_task(concurrent_status_work())
    try:
        await observer.on_chat_model_start(
            {}, [[HumanMessage(content="Observe this input without changing it.")]], run_id=uuid4()
        )
        await status_work
        assert released.is_set()
        assert len(observer.calls) == 1
    finally:
        released.set()
        if not status_work.done():
            status_work.cancel()
        await asyncio.gather(status_work, return_exceptions=True)
        await observer.finalize(cancelled=True)


async def test_cancelled_input_capture_cannot_claim_another_generation(observed):
    run, observer, _ = observed
    with pytest.raises(ServiceError) as error:
        await observer.journal.cancel_model_start(
            observer.invocation_id,
            "model:" + str(uuid4()),
            generation=run.generation + 1,
            parent_attempt_id=None,
            model_ref=None,
        )
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    page = await ExecutionReads(observer.journal.database).page(
        run.id, "attempts", limit=10, cursor=None, snapshot_cursor=None
    )
    assert not page.items


async def test_late_capture_cancellation_cannot_replace_an_existing_attempt(observed):
    run, observer, projection = observed
    identifier = uuid4()
    await observer.on_chat_model_start(
        {}, [[HumanMessage(content="Inspect the report.")]], run_id=identifier
    )
    try:
        await observer.journal.cancel_model_start(
            observer.invocation_id,
            "model:" + str(identifier),
            generation=run.generation,
            parent_attempt_id=None,
            model_ref=None,
        )
        page = await ExecutionReads(observer.journal.database).page(
            run.id, "attempts", limit=10, cursor=None, snapshot_cursor=None
        )
        assert [(item["kind"], item["status"]) for item in page.items] == [("model", "running")]
    finally:
        await projection.finalize(cancelled=True)
