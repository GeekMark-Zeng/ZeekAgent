"""Real SDK reasoning streams retain independent content and tool identities."""

import json

import httpx2
import pytest
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langgraph.graph import END, START, MessagesState, StateGraph

from tests.api.test_events import app as app
from tests.integrations.test_models import chat_stream, event
from tests.integrations.test_sdk_models import sdk_runtime as sdk_runtime
from tests.integrations.test_sdk_models import selected_runtime
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.modules.capabilities.models.internal.integrations.models import ModelFactory
from zeekagent.modules.storage.internal.application.execution_reads import ExecutionReads


@pytest.mark.parametrize("followup", ["text", "tool", "parallel_tools", "text_and_tools"])
async def test_native_reasoning_then_content_finishes_all_attempts(
    app, observed, sdk_runtime, followup
):
    run, observer, projection = observed
    root, reference = sdk_runtime
    requests, executions = [], []

    def double(value: int) -> int:
        """Double a number without external effects."""
        executions.append(value)
        return value * 2

    def respond(request):
        requests.append(json.loads(request.content))
        text = chat_stream()
        if len(requests) == 1:
            text = event(
                {
                    "id": "chatcmpl_test" if followup == "text" else "tool_response",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "role": "assistant",
                                "reasoning_content": "Actual reasoning",
                            },
                            "finish_reason": None,
                        }
                    ],
                }
            ) + (
                text
                if followup == "text"
                else tool_stream(
                    [("double", {"value": 6})]
                    + ([("double", {"value": 7})] if followup == "parallel_tools" else [])
                )
            )
            if followup == "text_and_tools":
                frames = text.split("\n\n")
                frames.insert(
                    1,
                    event(
                        {
                            "id": "tool_response",
                            "object": "chat.completion.chunk",
                            "created": 1,
                            "model": "test-model",
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {"content": "Working."},
                                    "finish_reason": None,
                                }
                            ],
                        }
                    ).strip(),
                )
                text = "\n\n".join(frames)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=text)

    async def authorize(binding):
        assert binding.provider.sdk_runtime_ref == reference

    factory = ModelFactory(
        app.state.credentials, authorize, data_dir=root, transport=httpx2.MockTransport(respond)
    )
    async with factory.open(selected_runtime(reference), callbacks=[observer]) as model:
        builder = StateGraph(MessagesState)
        builder.add_node("agent", create_agent(model, tools=[double]))
        builder.add_edge(START, "agent")
        builder.add_edge("agent", END)
        graph = builder.compile(checkpointer=app.state.connections.saver)
        try:
            async with await graph.astream_events(
                {"messages": [HumanMessage(content="Double six.")]},
                {"configurable": {"thread_id": run.thread_id}},
                version="v3",
            ) as stream:
                async for item in stream:
                    await projection.consume(dict(item))
                output = await stream.output()
        finally:
            await projection.finalize()
    assert output["messages"][-1].text == "Hello"
    expected = [] if followup == "text" else [6, 7] if followup == "parallel_tools" else [6]
    assert sorted(executions) == expected
    assert len(requests) == (1 if followup == "text" else 2)
    messages = await assistant_messages(app, run)
    assert all(item["status"] == "completed" for item in messages)
    assert messages[0]["content_blocks"][0]["type"] == "reasoning"
    assert messages[0]["content_blocks"][0]["text"] == "Actual reasoning"
    if followup != "text":
        assistant = next(item for item in requests[1]["messages"] if item["role"] == "assistant")
        assert assistant["reasoning_content"] == "Actual reasoning"
        assert [call["id"] for call in assistant["tool_calls"]] == [
            f"call_{index}" for index in range(len(expected))
        ]
    attempts = await ExecutionReads(app.state.connections.business).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    assert all(item["status"] == "succeeded" for item in attempts.items)
