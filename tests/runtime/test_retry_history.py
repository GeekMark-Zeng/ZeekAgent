"""Retry notices survive completion without becoming model input or replaying work."""

import asyncio

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.exceptions import ModelTimeoutError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from tests.integration.test_models import binding
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.context.api.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import ModelObserver
from zeekagent.adapters.models.api.models import model_retry_middleware
from zeekagent.adapters.storage.api.execution import ExecutionJournal
from zeekagent.adapters.storage.api.execution_reads import ExecutionReads
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.domain.errors import ServiceError


async def notices(database, session):
    page = await HistoryService(database).list_messages(
        session, role="system", limit=100, cursor=None, snapshot_cursor=None
    )
    return page.items


async def observer_for(execution):
    runs, _, session, *_ = execution
    run = await accept(runs, session)
    await runs.claim("retry-history")
    journal = ExecutionJournal(runs.database)
    invocation = await journal.begin_invocation(run.id, 1, "retry-history")
    return ModelObserver(journal, invocation.id), session


async def test_scheduled_retries_are_saved_before_dispatch_and_survive_success(
    execution, monkeypatch
):
    observer, session = await observer_for(execution)
    calls = 0

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        no_wait,
    )
    middleware = model_retry_middleware(
        on_retry=observer.retry, on_retry_async=observer.record_retry
    )

    async def handler(request):
        nonlocal calls
        saved = await notices(observer.journal.database, session)
        assert len(saved) == calls
        calls += 1
        if calls < 3:
            raise ModelTimeoutError("Private provider payload")
        return ModelResponse(result=[AIMessage(content="Recovered")])

    result = await middleware.awrap_model_call(
        ModelRequest(model=FakeMessagesListChatModel(responses=[]), messages=[]), handler
    )
    assert result.result[0].text == "Recovered" and calls == 3
    saved = await notices(observer.journal.database, session)
    data = [row["content_blocks"][0]["data"] for row in saved]
    assert [item["retry_attempt"] for item in data] == [1, 2]
    assert {item["max_retries"] for item in data} == {5}
    assert {item["reason"] for item in data} == {"timeout"}
    assert len({item["request_id"] for item in data}) == 1
    assert all(row["invocation_id"] == observer.invocation_id for row in saved)
    assert all(row["content_blocks"][0].get("text") is None for row in saved)
    assert "Private provider payload" not in str(saved)
    await observer.record_retry(
        data[0]["request_id"], 1, 5, ModelTimeoutError("Other private text")
    )
    assert await notices(observer.journal.database, session) == saved


async def test_cancellation_during_backoff_keeps_only_the_scheduled_retry(execution, monkeypatch):
    observer, session = await observer_for(execution)
    waiting = asyncio.Event()
    calls = 0

    async def wait(seconds):
        waiting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(
        "zeekagent.adapters.models.internal.integrations.model_retry_activity.wait_for_retry",
        wait,
    )
    middleware = model_retry_middleware(
        on_retry=observer.retry, on_retry_async=observer.record_retry
    )

    async def handler(request):
        nonlocal calls
        calls += 1
        raise ModelTimeoutError("Private provider payload")

    pending = asyncio.create_task(
        middleware.awrap_model_call(
            ModelRequest(model=FakeMessagesListChatModel(responses=[]), messages=[]), handler
        )
    )
    await asyncio.wait_for(waiting.wait(), timeout=5)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    saved = await notices(observer.journal.database, session)
    assert calls == 1 and len(saved) == 1
    assert saved[0]["content_blocks"][0]["data"]["retry_attempt"] == 1


async def test_retry_notice_is_not_model_input_and_cannot_append_after_invocation_completion(
    execution,
):
    observer, session = await observer_for(execution)
    invocation = await ExecutionReads(observer.journal.database).invocation(observer.invocation_id)
    assembler = ContextAssembler(observer.journal.database)
    before = await assembler.for_run(invocation.run_id, binding("openai_chat").profile)
    await observer.record_retry("request", 1, 5, ModelTimeoutError("Private provider details"))
    after = await assembler.for_run(invocation.run_id, binding("openai_chat").profile)
    assert [item.model_dump() for item in after.messages] == [
        item.model_dump() for item in before.messages
    ]
    assert after.source_ids == before.source_ids
    await observer.journal.finish_invocation(observer.invocation_id, "succeeded")
    await observer.record_retry("request", 1, 5, ModelTimeoutError("Repeated observation"))
    with pytest.raises(ServiceError, match="active invocation"):
        await observer.record_retry("request", 2, 5, ModelTimeoutError("Late observation"))
    with pytest.raises(ServiceError, match="identity was reused"):
        await observer.record_retry("request", 1, 3, ModelTimeoutError("Conflicting maximum"))
    assert len(await notices(observer.journal.database, session)) == 1


async def test_notice_storage_failure_does_not_replay_a_model_request():
    calls = 0

    async def cannot_record(*args):
        raise OSError("Local storage unavailable")

    async def handler(request):
        nonlocal calls
        calls += 1
        raise ModelTimeoutError("Private provider details")

    middleware = model_retry_middleware(on_retry_async=cannot_record)
    with pytest.raises(ServiceError, match="retry could not be recorded"):
        await middleware.awrap_model_call(
            ModelRequest(model=FakeMessagesListChatModel(responses=[]), messages=[]), handler
        )
    assert calls == 1
