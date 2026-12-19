"""Provider continuation metadata survives history assembly without replaying effects."""

from importlib.resources import files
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
from zeekagent.adapters.engines.langgraph.context.internal.runtime.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.adapters.models.internal.integrations.sdk_environments import (
    SDKRuntimePlan,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.domain.resources import ContentBlock


@pytest.mark.parametrize("foreign", [False, True])
async def test_steered_history_restores_native_metadata_and_quotes_derived_reply(
    execution, foreign
):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("native-history")
    configuration = await runs.configuration(run.id)
    binding = configuration.model_binding
    plan = SDKRuntimePlan.model_validate_json(
        files("zeekagent.resources")
        .joinpath("providers/sdk-runtime-locks/chatdeepseek-win32-amd64.json")
        .read_bytes()
    )
    binding.provider = ProviderDefinition.model_validate(
        {
            **binding.provider.model_dump(mode="json"),
            "integration_id": "chatdeepseek",
            "sdk_runtime_ref": plan.reference,
        }
    )
    invocation = await driver.journal.begin_invocation(
        run.id, run.generation, "native-history", model_ref=binding.model_ref
    )
    attempt = await driver.journal.begin_attempt(
        invocation.id,
        "completed-read",
        kind="model",
        model_ref="another/model" if foreign else binding.model_ref,
    )
    history = HistoryService(runs.database)
    async with runs.database.transaction() as transaction:
        source = await history.record_message(
            transaction,
            session,
            "assistant",
            [
                ContentBlock(type="reasoning", text="Actual saved provider metadata." * 100),
                ContentBlock(
                    type="tool_call",
                    tool_name="read_file",
                    tool_call_id="read-once",
                    data={"path": "file.txt"},
                ),
            ],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
            attempt_id=attempt.id,
        )
        await history.record_message(
            transaction,
            session,
            "tool",
            [
                ContentBlock(
                    type="tool_result",
                    tool_name="read_file",
                    tool_call_id="read-once",
                    text="Already observed file content.",
                )
            ],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
        )
        reply = await history.record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="I will change the interaction to manual turns.")],
            turn_id=run.turn_id,
            invocation_id=invocation.id,
        )
    prepared = await ContextAssembler(runs.database).for_run(run.id, binding.profile)
    observer = ModelObserver(driver.journal, invocation.id)
    observer.source_aliases = prepared.source_aliases
    middleware = context_compression_middleware.ContextCompressionMiddleware(
        ArtifactService(runs.database, driver.settings),
        run,
        configuration,
        observer,
        SimpleNamespace(summarize=AsyncMock(side_effect=AssertionError("Unexpected summary"))),
    )

    async def dispatch(request):
        native = next(item for item in request.messages if item.id == source.id)
        if foreign:
            assert isinstance(native, HumanMessage)
            assert "Already observed file content." in native.text
            assert "Actual saved provider metadata." not in native.text
            assert len(native.additional_kwargs["zeek_quoted_history_sources"]) == 2
        else:
            assert isinstance(native, AIMessage)
            assert (
                native.additional_kwargs.get("reasoning_content")
                == "Actual saved provider metadata." * 100
            )
            assert native.tool_calls[0]["id"] == "read-once"
            assert (
                estimate_input([request.messages], {}).total
                > estimate_input([list(prepared.messages)], {}).total + 500
            )
        acknowledgement = next(item for item in request.messages if item.id == reply.id)
        assert isinstance(acknowledgement, HumanMessage)
        assert "manual turns" in acknowledgement.text
        assert acknowledgement.additional_kwargs["zeek_runtime_context"] == "quoted_history"
        assert [getattr(item, "tool_call_id", None) for item in request.messages].count(
            "read-once"
        ) == (0 if foreign else 1)
        return ModelResponse(result=[AIMessage(content="Continue the revised task.")])

    await middleware.awrap_model_call(
        ModelRequest(
            model=FakeMessagesListChatModel(responses=[]),
            messages=list(prepared.messages),
            state={"messages": prepared.messages},
        ),
        dispatch,
    )
    assert next(item for item in prepared.messages if item.id == source.id).additional_kwargs == {}
