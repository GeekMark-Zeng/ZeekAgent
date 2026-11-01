"""Live retry feedback follows the native bounded retry lifecycle."""

import asyncio

import httpx
import openai
import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.api.models import (
    model_retry_middleware,
    transient_model_error,
)


def request():
    return ModelRequest(model=FakeMessagesListChatModel(responses=[]), messages=[])


@pytest.fixture(autouse=True)
def no_retry_waits(monkeypatch):
    async def no_wait(seconds):
        await asyncio.sleep(0)

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.models.internal.integrations.model_retry_activity.wait_for_retry",
        no_wait,
    )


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
        (1, 5),
        (2, 5),
        (3, 5),
    ]
    assert len({item[0] for item in notices}) == 1
    assert notices[-1][3] is None


async def test_exhaustion_retains_timeout_cause_after_six_calls_and_clears_feedback():
    middleware, notices = retry_feedback()
    failure = ModelTimeoutError("Private transport details")
    calls = 0

    async def handler(value):
        nonlocal calls
        calls += 1
        raise failure

    with pytest.raises(ServiceError) as caught:
        await middleware.awrap_model_call(request(), handler)
    assert caught.value.__cause__ is failure
    assert calls == 6
    assert [item[1] for item in notices if item[3] is not None] == [1, 2, 3, 4, 5]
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
    assert notices[-1][1:3] == (1, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert notices[-1][3] is None
    assert calls == 2


@pytest.mark.parametrize(
    "failure_type", [ModelTimeoutError, ModelConnectionError, ModelRateLimitError, ModelAPIError]
)
async def test_external_failures_get_five_scheduled_retries_before_safe_exhaustion(
    monkeypatch, failure_type
):
    waits = []

    async def wait(delay):
        waits.append(delay)

    monkeypatch.setattr(
        "zeekagent.modules.capabilities.models.internal.integrations.model_retry_activity.wait_for_retry",
        wait,
        raising=False,
    )
    middleware, notices = retry_feedback()
    calls = 0

    async def fail(value):
        nonlocal calls
        calls += 1
        raise failure_type("Private provider details")

    with pytest.raises(ServiceError) as caught:
        await middleware.awrap_model_call(request(), fail)
    assert calls == 6
    assert waits == [0, 10, 30, 60, 120]
    assert [(item[1], item[2]) for item in notices if item[3] is not None] == [
        (1, 5),
        (2, 5),
        (3, 5),
        (4, 5),
        (5, 5),
    ]
    assert caught.value.details["external_request_exhausted"] is True
    assert caught.value.details["retry_count"] == 5
    assert "Private" not in caught.value.message
    assert notices[-1][3] is None


@pytest.mark.parametrize(
    "status, retryable",
    [(401, False), (403, False), (400, False), (408, True), (429, True), (500, True), (503, True)],
)
def test_native_provider_statuses_keep_permanent_and_transient_failures_distinct(status, retryable):
    response = httpx.Response(status, request=httpx.Request("POST", "https://provider.invalid"))
    error = openai.APIStatusError("Private provider payload", response=response, body={})
    assert transient_model_error(error) is retryable


def test_synchronous_model_calls_use_the_same_bounded_schedule(monkeypatch):
    waits = []
    monkeypatch.setattr(
        "zeekagent.modules.capabilities.models.internal.integrations.model_retry_activity.wait_for_retry_sync",
        waits.append,
    )
    middleware, notices = retry_feedback()
    calls = 0

    def fail(value):
        nonlocal calls
        calls += 1
        raise ModelConnectionError("Private diagnostics")

    with pytest.raises(ServiceError):
        middleware.wrap_model_call(request(), fail)
    assert calls == 6 and waits == [0, 10, 30, 60, 120]
    assert notices[-1][3] is None
