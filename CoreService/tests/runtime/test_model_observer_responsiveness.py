"""Request auditing must keep the event loop available for status, steering, and cancellation."""

import asyncio
import threading
from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage

from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import observed as observed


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
