"""Request auditing must keep the event loop available for status, steering, and cancellation."""

import asyncio
import threading
from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage

from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads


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
    import zeekagent.modules.execution.internal.runtime.model_observer as module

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
