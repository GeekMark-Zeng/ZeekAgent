"""Exercise the real tool-call boundary with an observed model owner and frozen workspace."""

import asyncio
import json
from uuid import uuid4

import pytest
from langchain.agents.middleware.types import ToolCallRequest
from langchain_core.messages import AIMessage, ToolMessage
from sqlalchemy import update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_module_pipeline_runtime import pipeline as pipeline
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ObservedModelCall,
)
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize(
    "failure", ["missing_copy", "wrong_session", "wrong_workspace", "wrong_root"]
)
async def test_stale_workspace_binding_cannot_be_used_as_an_execution_directory(pipeline, failure):
    tools = pipeline.parent
    copy = await tools.copy()
    async with tools.journal.database.transaction() as tx:
        if failure == "missing_copy":
            await tx.connection.execute(
                update(sessions)
                .where(sessions.c.id == copy.session_id)
                .values(working_copy_id="copy-pending-recovery")
            )
        else:
            field = {
                "wrong_session": "session_id",
                "wrong_workspace": "workspace_id",
                "wrong_root": "root_path",
            }[failure]
            snapshot = copy.model_copy(update={field: "another-owner"})
            await tx.connection.execute(
                update(working_copies)
                .where(working_copies.c.id == copy.id)
                .values(snapshot_json=snapshot.model_dump(mode="json"))
            )
    with pytest.raises(ServiceError) as rejected:
        await tools.copy()
    assert rejected.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def request_for(tools, name, arguments, *, advertised=None):
    identifier = str(uuid4())
    call = {"id": identifier, "name": name, "args": arguments, "type": "tool_call"}
    model = await tools.journal.begin_attempt(
        tools.observer.invocation_id, identifier, kind="model"
    )
    message = await tools.observer.streams.open(model.id)
    observed = ObservedModelCall(
        attempt_id=model.id,
        message_id=message.id,
        output=AIMessage(content="", tool_calls=[call]),
        tool_names=(name,) if advertised is None else advertised,
    )
    observed.completed.set()
    await tools.journal.finish_attempt(model.id, "succeeded")
    tools.observer.calls[identifier] = observed
    tool = next(item for item in tools.tools if item.name == name)
    return ToolCallRequest(tool_call=call, tool=tool, state={}, runtime=None)


async def test_artifact_io_does_not_serialize_workspace_writers(pipeline):
    tools = pipeline.parent
    request = await request_for(tools, "read_artifact", {"artifact_id": "saved"})
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_read(request):
        entered.set()
        await release.wait()
        return ToolMessage(content="immutable", tool_call_id=request.tool_call["id"])

    read = asyncio.create_task(tools.awrap_tool_call(request, delayed_read))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        async with asyncio.timeout(1), tools.file_lock:
            assert not read.done()
    finally:
        release.set()
        result = await asyncio.wait_for(read, 3)
    assert result.content == "immutable" and result.status == "success"


async def test_tool_hidden_from_the_originating_request_is_rejected_before_its_handler(pipeline):
    tools = pipeline.parent
    request = await request_for(tools, "read_file", {"path": "a.py"}, advertised=("read_artifact",))
    calls = []

    async def read(request):
        calls.append(request.tool_call)
        return ToolMessage(content="file content", tool_call_id=request.tool_call["id"])

    result = await tools.awrap_tool_call(request, read)
    assert not calls
    assert result.status == "error"
    feedback = json.loads(result.content)
    assert feedback["error"] == "tool_unavailable" and feedback["executed"] is False
    assert "read_file" not in feedback["candidates"]


async def test_observed_tool_identity_cannot_be_reassigned_to_a_different_tool(pipeline):
    tools = pipeline.parent
    request = await request_for(
        tools, "read_file", {"path": "a.py"}, advertised=("read_file", "read_artifact")
    )
    changed = request.override(
        tool_call={**request.tool_call, "name": "read_artifact", "args": {"artifact_id": "saved"}}
    )

    async def unrelated(request):
        pytest.fail("A different tool received the original call ID.")

    with pytest.raises(ServiceError) as rejected:
        await tools.awrap_tool_call(changed, unrelated)
    assert rejected.value.code == ErrorCode.DEPENDENCY_CONFLICT


async def test_duplicate_registration_cannot_replace_an_existing_tool(pipeline):
    tools = pipeline.parent
    original = tuple(tools.tools)
    with pytest.raises(ServiceError) as rejected:
        tools.feedback.register()
    assert rejected.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert tuple(tools.tools) == original


async def test_result_write_failure_cannot_commit_a_successful_tool_attempt(pipeline, monkeypatch):
    tools = pipeline.parent
    request = await request_for(tools, "read_file", {"path": "a.py"})
    original = HistoryService.record_message

    async def unavailable(history, transaction, session_id, role, *args, **kwargs):
        written = await original(history, transaction, session_id, role, *args, **kwargs)
        if role == "tool":
            raise RuntimeError("private database detail")
        return written

    async def result(request):
        return ToolMessage(content="file content", tool_call_id=request.tool_call["id"])

    monkeypatch.setattr(HistoryService, "record_message", unavailable)
    with pytest.raises(ServiceError) as failure:
        await tools.awrap_tool_call(request, result)
    assert failure.value.details["recovery_required"] is True
    assert "private database detail" not in str(failure.value)
    reads = ExecutionReads(tools.journal.database)
    attempts = await reads.page(
        tools.run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    (attempt,) = [row for row in attempts.items if row["kind"] == "tool"]
    assert attempt["status"] == "failed"
    log = EventLog(tools.journal.database)
    scope = EventScope(run_id=tools.run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    assert not any(
        event.attempt_id == attempt["id"] and event.type == "message.completed" for event in events
    )
    assert [
        event.payload["status"]
        for event in events
        if event.attempt_id == attempt["id"] and event.type == "attempt.finished"
    ] == ["failed"]
