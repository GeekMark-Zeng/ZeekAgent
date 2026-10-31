"""Live retry feedback follows the native bounded retry lifecycle."""

import asyncio

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.exceptions import ModelTimeoutError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.api.models import model_retry_middleware


def request():
    return ModelRequest(model=FakeMessagesListChatModel(responses=[]), messages=[])


def retry_feedback():
    notices = []
    middleware = model_retry_middleware(on_retry=lambda *args: notices.append(args))
    middleware.initial_delay = 0
    middleware.jitter = False
    return middleware, notices


async def test_timeout_retries_report_real_counts_and_clear_after_success():
    middleware, notices = retry_feedback()
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        if calls <= 3:
            raise ModelTimeoutError("Private transport details")
        return ModelResponse(result=[AIMessage(content="Recovered")])

    result = await middleware.awrap_model_call(request(), handler)
    assert result.result[0].text == "Recovered"
    assert calls == 4
    assert [(item[1], item[2]) for item in notices if item[3] is not None] == [
        (1, 3),
        (2, 3),
        (3, 3),
    ]
    assert len({item[0] for item in notices}) == 1
    assert notices[-1][3] is None


async def test_exhaustion_raises_original_timeout_after_four_calls_and_clears_feedback():
    middleware, notices = retry_feedback()
    failure = ModelTimeoutError("Private transport details")
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        raise failure

    with pytest.raises(ModelTimeoutError) as caught:
        await middleware.awrap_model_call(request(), handler)
    assert caught.value is failure
    assert calls == 4
    assert [item[1] for item in notices if item[3] is not None] == [1, 2, 3]
    assert notices[-1][3] is None


async def test_next_request_has_an_independent_retry_counter():
    middleware, notices = retry_feedback()
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        if calls % 2:
            raise ModelTimeoutError("Timeout")
        return ModelResponse(result=[AIMessage(content="Recovered")])

    await middleware.awrap_model_call(request(), handler)
    await middleware.awrap_model_call(request(), handler)
    retries = [item for item in notices if item[3] is not None]
    assert [item[1] for item in retries] == [1, 1]
    assert retries[0][0] != retries[1][0]


async def test_local_permission_failure_does_not_schedule_a_retry():
    middleware, notices = retry_feedback()
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Permission denied", 403)

    with pytest.raises(ServiceError):
        await middleware.awrap_model_call(request(), handler)
    assert calls == 1
    assert not any(item[3] is not None for item in notices)


async def test_cancelling_an_inflight_retry_removes_live_feedback():
    middleware, notices = retry_feedback()
    retry_started = asyncio.Event()
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ModelTimeoutError("Timeout")
        retry_started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(middleware.awrap_model_call(request(), handler))
    await retry_started.wait()
    assert notices[-1][1:3] == (1, 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert notices[-1][3] is None
    assert calls == 2
