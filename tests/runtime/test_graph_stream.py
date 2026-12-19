"""Run the native outer graph and inner agent through durable message projection."""

import asyncio

import httpx2
import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.language_models.fake_chat_models import (
    FakeListChatModel,
    FakeListChatModelError,
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from tests.api.test_events import app as app
from tests.api.test_events import seed_run
from tests.integration.test_models import STREAMS, binding
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_scope import (
    ModelCallScope,
)
from zeekagent.adapters.engines.langgraph.graph_stream import stream_graph
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.fixture
async def observed(app):
    run = await seed_run(app)
    await app.state.runs.claim("worker")
    journal = ExecutionJournal(app.state.connections.business)
    invocation = await journal.begin_invocation(run.id, 1, "main", model_ref="test/model")
    observer = ModelObserver(journal, invocation.id)
    return run, observer, GraphEventProjection(observer)


def graph(app, model, middleware=None):
    builder = StateGraph(MessagesState)
    builder.add_node("agent", create_agent(model, middleware=middleware or []))
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    return builder.compile(
        checkpointer=app.state.connections.saver, store=app.state.connections.store
    )


async def execute(app, run, model, projection, middleware=None):
    compiled = graph(app, model, middleware)
    config = {"configurable": {"thread_id": run.thread_id}}
    try:
        output = await stream_graph(
            compiled,
            {"messages": [HumanMessage(content="Hello")]},
            config,
            consume=projection.consume,
        )
    finally:
        await projection.finalize()
    return output, await compiled.aget_state(config)


async def assistant_messages(app, run):
    page = await HistoryService(app.state.connections.business).list_messages(
        run.session_id,
        limit=50,
        cursor=None,
        snapshot_cursor=None,
        role="assistant",
        invocation_id=None,
    )
    return page.items


@pytest.mark.parametrize("protocol", list(STREAMS))
async def test_native_protocol_graph_output_matches_persistent_message_and_checkpoint(
    app, observed, protocol
):
    run, observer, projection = observed

    async def authorized(selected):
        assert selected.model_ref == "test/test-model"

    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=STREAMS[protocol]().encode()
        )
    )
    factory = ModelFactory(app.state.credentials, authorized, transport=transport)
    async with factory.open(binding(protocol), callbacks=[observer]) as model:
        output, checkpoint = await execute(app, run, model, projection)
    messages = await assistant_messages(app, run)
    assert len(messages) == 1
    assert messages[0]["status"] == "completed"
    assert messages[0]["content_blocks"][0]["text"] == "Hello"
    assert output["messages"][-1].text == "Hello"
    assert checkpoint.values["messages"][-1].text == "Hello"
    assert (await app.state.runs.get(run.id)).usage.total_tokens == 5
    assert len(observer.calls) == 1


async def test_native_retry_does_not_merge_failed_output_into_the_successful_attempt(app, observed):
    run, observer, projection = observed
    model = FakeListChatModel(responses=["AB", "X"], error_on_chunk_number=1, callbacks=[observer])
    retry = ModelRetryMiddleware(
        max_retries=1,
        retry_on=(FakeListChatModelError,),
        initial_delay=0,
        jitter=False,
        on_failure="error",
    )
    output, _ = await execute(app, run, model, projection, [retry])
    assert output["messages"][-1].text == "X"
    messages = await assistant_messages(app, run)
    assert [(item["status"], item["content_blocks"][0]["text"]) for item in messages] == [
        ("failed", "A"),
        ("completed", "X"),
    ]
    assert messages[0]["attempt_id"] != messages[1]["attempt_id"]


async def test_native_failure_preserves_partial_text_and_failed_attempt(app, observed):
    run, observer, projection = observed
    model = FakeListChatModel(responses=["AB"], error_on_chunk_number=1, callbacks=[observer])
    with pytest.raises(FakeListChatModelError):
        await execute(app, run, model, projection)
    messages = await assistant_messages(app, run)
    assert messages[0]["status"] == "failed"
    assert messages[0]["content_blocks"][0]["text"] == "A"
    attempts = await ExecutionReads(app.state.connections.business).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert attempts.items[0]["status"] == "failed"
    assert attempts.items[0]["error"]["message"] == "Model execution did not complete."


async def test_early_native_stream_abort_finalizes_partial_output_and_releases_the_graph(
    app, observed
):
    run, observer, projection = observed

    class OpenResponse(httpx2.AsyncByteStream):
        def __init__(self):
            self.closed = False

        async def __aiter__(self):
            yield (STREAMS["openai_chat"]().split("\n\n")[0] + "\n\n").encode()
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    response = OpenResponse()

    async def authorized(selected):
        assert selected.model_ref == "test/test-model"

    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, stream=response
        )
    )
    factory = ModelFactory(app.state.credentials, authorized, transport=transport)
    async with factory.open(binding("openai_chat"), callbacks=[observer]) as model:
        scope = ModelCallScope()
        compiled = graph(app, model, [scope])
        partial = asyncio.Event()

        async def observe(event):
            await projection.consume(event)
            if event["method"] == "messages" and event["params"]["data"][0].text == "Hello":
                partial.set()

        async with asyncio.timeout(5):
            task = asyncio.create_task(
                stream_graph(
                    compiled,
                    {"messages": [HumanMessage(content="Hello")]},
                    {"configurable": {"thread_id": run.thread_id}},
                    consume=observe,
                )
            )
            try:
                await partial.wait()
                await scope.cancel()
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    assert response.closed
    await projection.finalize(cancelled=True)
    messages = await assistant_messages(app, run)
    assert messages[0]["status"] == "failed"
    assert messages[0]["content_blocks"][0]["text"] == "Hello"
    scope = EventScope(run_id=run.id)
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    events = (await app.state.events.read(scope, cursor)).events
    assert any(
        event.type == "attempt.finished" and event.payload["status"] == "cancelled"
        for event in events
    )


async def test_closed_model_scope_refuses_new_dispatch_without_creating_an_attempt(app, observed):
    run, observer, projection = observed
    scope = ModelCallScope()
    await scope.cancel()
    model = FakeListChatModel(responses=["Must not execute"], callbacks=[observer])
    with pytest.raises(ServiceError) as error:
        await execute(app, run, model, projection, [scope])
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert observer.calls == {}
    assert await assistant_messages(app, run) == []


async def test_native_reasoning_content_is_projected_as_public_reasoning_events(app, observed):
    run, observer, projection = observed
    model = FakeMessagesListChatModel(
        responses=[
            AIMessage(
                content=[
                    {"type": "reasoning", "reasoning": "Public explanation"},
                    {"type": "text", "text": "Answer"},
                ]
            )
        ],
        callbacks=[observer],
    )
    await execute(app, run, model, projection)
    messages = await assistant_messages(app, run)
    assert [(block["type"], block["text"]) for block in messages[0]["content_blocks"]] == [
        ("reasoning", "Public explanation"),
        ("text", "Answer"),
    ]
    scope = EventScope(run_id=run.id)
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    events = (await app.state.events.read(scope, cursor)).events
    assert any(
        event.type == "reasoning.delta" and event.payload["text"] == "Public explanation"
        for event in events
    )
