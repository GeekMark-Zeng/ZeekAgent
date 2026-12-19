"""Compression counts the stateless provider input without losing durable output."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.context.internal.runtime import (
    context_compression_middleware,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.resources import ContentBlock


@pytest.mark.parametrize("encrypted", [False, True])
async def test_responses_compression_excludes_only_unreplayed_reasoning(execution, encrypted):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("reasoning-projection")
    configuration = await runs.configuration(run.id)
    configuration.model_binding.provider.protocol = "openai_responses"
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "projection")
    observer = ModelObserver(driver.journal, invocation.id)
    runner = SimpleNamespace(summarize=AsyncMock(side_effect=ValueError("Unexpected compression")))
    middleware = context_compression_middleware.ContextCompressionMiddleware(
        ArtifactService(runs.database, driver.settings),
        run,
        configuration,
        observer,
        runner,
    )
    block = {
        "type": "reasoning",
        "summary": [{"type": "summary_text", "text": "Large historical reasoning " * 6000}],
    }
    if encrypted:
        block["encrypted_content"] = "opaque-provider-state"
    inputs = [
        HumanMessage("Original request", id="user"),
        AIMessage(content=[block, {"type": "text", "text": "Verified facts"}], id="answer"),
        HumanMessage("Continue", id="next"),
    ]
    async with runs.database.transaction() as transaction:
        source = await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="Verified facts")],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
        )
    inputs[1] = inputs[1].model_copy(update={"id": source.id})
    original = deepcopy(inputs)
    captured = []

    async def handler(request):
        captured.extend(request.messages)
        return ModelResponse(result=[AIMessage("Done")])

    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[]),
        messages=inputs,
        state={"messages": inputs},
        runtime=None,
    )
    if encrypted:
        with pytest.raises(ValueError, match="Unexpected compression"):
            await middleware.awrap_model_call(request, handler)
        runner.summarize.assert_awaited_once()
    else:
        await middleware.awrap_model_call(request, handler)
        runner.summarize.assert_not_called()
        assert captured[1].content == [{"type": "text", "text": "Verified facts"}]
        assert any(
            item.code == "context_reasoning_projection" for item in observer.context_diagnostics
        )
    assert inputs == original


@pytest.mark.parametrize("failure", ["format", "permission"])
async def test_compression_cannot_bypass_capacity_or_permission(execution, failure):
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.summary_recovery import (
        InvalidSummary,
        SummaryGenerationFailure,
    )
    from zeekagent.domain.errors import ErrorCode, ServiceError

    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("compression-boundary")
    configuration = await runs.configuration(run.id)
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "boundary")
    observer = ModelObserver(driver.journal, invocation.id)
    error = (
        SummaryGenerationFailure(InvalidSummary())
        if failure == "format"
        else ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "Permission revoked",
            403,
        )
    )
    runner = SimpleNamespace(summarize=AsyncMock(side_effect=error))
    middleware = context_compression_middleware.ContextCompressionMiddleware(
        ArtifactService(runs.database, driver.settings),
        run,
        configuration,
        observer,
        runner,
    )
    inputs = [
        HumanMessage("Constraint", id="user"),
        AIMessage("Saved evidence " * 24000, id="answer"),
        HumanMessage("Continue", id="next"),
    ]
    async with runs.database.transaction() as transaction:
        source = await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text=inputs[1].text)],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
        )
    inputs[1] = inputs[1].model_copy(update={"id": source.id})
    dispatch = AsyncMock()
    request = ModelRequest(
        model=FakeMessagesListChatModel(responses=[]),
        messages=inputs,
        state={"messages": inputs},
        runtime=None,
    )
    with pytest.raises(SummaryGenerationFailure if failure == "format" else ServiceError) as raised:
        await middleware.awrap_model_call(request, dispatch)
    if failure == "permission":
        assert raised.value is error
    dispatch.assert_not_awaited()
    runner.summarize.assert_awaited_once()
