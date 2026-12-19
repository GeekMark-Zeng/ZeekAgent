"""Fallback resources are acquired only after an eligible primary failure."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.exceptions import ModelAPIError
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage

from tests.integration.test_models import binding
from zeekagent.adapters.engines.langgraph.execution.api.model_fallback import open_run_models
from zeekagent.domain.errors import ErrorCode, ServiceError


class Factory:
    def __init__(self):
        self.opened = []
        self.closed = []

    @asynccontextmanager
    async def open(self, definition, *, callbacks):
        name = definition.model_ref
        self.opened.append(name)
        try:
            yield FakeListChatModel(
                responses=[name],
                metadata={"zeek_model_ref": name},
                profile={"tool_calling": True, "structured_output": True},
            )
        finally:
            self.closed.append(name)


def configuration():
    first = binding("openai_chat")
    second = first.model_copy(update={"model_ref": "backup/second"})
    third = first.model_copy(update={"model_ref": "backup/third"})
    return SimpleNamespace(model_binding=first, fallback_bindings=[second, third])


async def test_successful_primary_does_not_open_any_fallback():
    factory = Factory()
    config = configuration()
    async with open_run_models(factory, config, []) as (model, middleware):

        async def success(request):
            return ModelResponse(result=[AIMessage(content="Ready")], structured_response=None)

        response = await middleware[0].awrap_model_call(
            ModelRequest(model=model, messages=[HumanMessage(content="Hello")]), success
        )
        assert response.result[0].text == "Ready"
        assert factory.opened == [config.model_binding.model_ref]
    assert factory.closed == factory.opened


async def test_only_the_used_fallback_opens_without_repeating_primary():
    factory = Factory()
    config = configuration()
    attempts = []
    async with open_run_models(factory, config, []) as (model, middleware):

        async def respond(request):
            name = request.model.metadata["zeek_model_ref"]
            attempts.append(name)
            if name == config.model_binding.model_ref:
                raise ModelAPIError("The provider is unavailable.")
            return ModelResponse(result=[AIMessage(content="Recovered")], structured_response=None)

        await middleware[0].awrap_model_call(
            ModelRequest(model=model, messages=[HumanMessage(content="Hello")]), respond
        )
        assert attempts == [config.model_binding.model_ref, "backup/second"]
        assert factory.opened == attempts
        assert factory.closed == []
    assert factory.closed == list(reversed(factory.opened))


async def test_permission_failure_does_not_initialize_fallback_resources():
    factory = Factory()
    config = configuration()
    async with open_run_models(factory, config, []) as (model, middleware):

        async def denied(request):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Permission changed.", 403)

        with pytest.raises(ServiceError, match="Permission changed"):
            await middleware[0].awrap_model_call(
                ModelRequest(model=model, messages=[HumanMessage(content="Hello")]), denied
            )
        assert factory.opened == [config.model_binding.model_ref]


async def test_later_fallback_is_acquired_only_after_earlier_candidates_fail():
    factory = Factory()
    config = configuration()
    attempts = []
    async with open_run_models(factory, config, []) as (model, middleware):

        async def respond(request):
            name = request.model.metadata["zeek_model_ref"]
            attempts.append(name)
            assert factory.opened == attempts
            if name != "backup/third":
                raise ModelAPIError("The candidate is unavailable.")
            return ModelResponse(result=[AIMessage(content="Recovered")])

        response = await middleware[0].awrap_model_call(
            ModelRequest(model=model, messages=[HumanMessage(content="Hello")]), respond
        )
        assert response.result[0].text == "Recovered"
        assert attempts == [config.model_binding.model_ref, "backup/second", "backup/third"]
    assert factory.closed == list(reversed(attempts))
