"""Output persistence errors cannot leave unrelated model attempts active."""

from uuid import uuid4

import pytest
from langchain_core.messages import HumanMessage

from tests.api.test_events import app as app
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_projection_flush_failure_still_finishes_the_model_attempt(
    app, observed, monkeypatch
):
    run, observer, projection = observed
    native_id = uuid4()
    await observer.on_chat_model_start({}, [[HumanMessage(content="Inspect.")]], run_id=native_id)

    async def fail_append(*args, **kwargs):
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Stream output persistence failed.", 409)

    monkeypatch.setattr(observer.streams, "append", fail_append)
    event = {
        "method": "messages",
        "seq": 1,
        "params": {
            "data": (
                {
                    "event": "content-block-delta",
                    "index": 0,
                    "delta": {"type": "text-delta", "text": "Partial"},
                },
                {"run_id": str(native_id)},
            )
        },
    }
    with pytest.raises(ServiceError, match="Stream output persistence failed"):
        await projection.consume(event)
    with pytest.raises(ServiceError, match="Stream output persistence failed"):
        await projection.finalize()
    attempts = await ExecutionReads(app.state.connections.business).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert [item["status"] for item in attempts.items] == ["failed"]
    assert [item["status"] for item in await assistant_messages(app, run)] == ["failed"]


async def test_one_message_seal_failure_does_not_leave_another_attempt_running(
    app, observed, monkeypatch
):
    run, observer, _ = observed
    for _ in range(2):
        await observer.on_chat_model_start({}, [[HumanMessage(content="Inspect.")]], run_id=uuid4())
    original = observer.streams.seal
    first = True

    async def fail_first_seal(*args, **kwargs):
        nonlocal first
        if first:
            first = False
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Message sealing failed.", 409)
        return await original(*args, **kwargs)

    monkeypatch.setattr(observer.streams, "seal", fail_first_seal)
    with pytest.raises(ServiceError, match="Message sealing failed"):
        await observer.finalize()
    attempts = await ExecutionReads(app.state.connections.business).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert [item["status"] for item in attempts.items] == ["failed", "failed"]
    assert [item["status"] for item in await assistant_messages(app, run)] == [
        "streaming",
        "failed",
    ]


@pytest.mark.parametrize("dispatch_failure", [False, True])
async def test_finalization_failure_keeps_the_cause_and_requires_reconciliation(
    execution, monkeypatch, dispatch_failure
):
    runs, driver, session_id, _, _, _ = execution

    def reject_dispatch(authorize):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Dispatch is no longer authorized.", 403)

    async def fail_finalize(self, **kwargs):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "Output records could not be finalized.", 409
        )

    monkeypatch.setattr(GraphEventProjection, "finalize", fail_finalize)
    if dispatch_failure:
        driver.factory_builder = reject_dispatch
    accepted = await accept(runs, session_id)
    claimed = await runs.claim("worker")
    await driver.execute(claimed)
    run = await runs.get(accepted.id)
    assert run.status == "recovery_required"
    assert run.reason == (
        "Dispatch is no longer authorized."
        if dispatch_failure
        else "Output records could not be finalized."
    )
