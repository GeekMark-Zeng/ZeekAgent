"""Readable reasoning is a live activity, while delivery authority still gates final prose."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_stage import (
    ModelStage,
    current_model_stage,
)


async def test_execution_streams_readable_reasoning_without_publishing_a_final_handoff(
    app, observed
):
    run, observer, projection = observed
    native_id = uuid4()
    stage = current_model_stage.set(ModelStage("implementation", run.id, 1))
    try:
        await observer.on_chat_model_start(
            {}, [[HumanMessage(content="Inspect.")]], run_id=native_id
        )
    finally:
        current_model_stage.reset(stage)
    for sequence, (kind, text) in enumerate(
        [("reasoning", "Compare the actual states."), ("text", "Everything is complete.")], 1
    ):
        await projection.consume(
            {
                "method": "messages",
                "seq": sequence,
                "params": {
                    "data": (
                        {
                            "event": "content-block-delta",
                            "index": sequence - 1,
                            "delta": {
                                "type": kind + "-delta",
                                "reasoning" if kind == "reasoning" else "text": text,
                            },
                        },
                        {"run_id": str(native_id)},
                    )
                },
            }
        )
    await projection.flush()
    live = await assistant_messages(app, run)
    assert len(live) == 1
    assert [(block["type"], block["text"]) for block in live[0]["content_blocks"]] == [
        ("reasoning", "Compare the actual states.")
    ]
    await observer.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content=[
                                {"type": "reasoning", "reasoning": "Compare the actual states."},
                                {"type": "text", "text": "Everything is complete."},
                            ]
                        )
                    )
                ]
            ]
        ),
        run_id=native_id,
    )
    await projection.finalize()
    final = await assistant_messages(app, run)
    assert final[0]["status"] == "completed"
    assert [block["type"] for block in final[0]["content_blocks"]] == ["reasoning"]
    assert final[0]["content_blocks"][0]["block_id"] == live[0]["content_blocks"][0]["block_id"]


@pytest.mark.parametrize("finish_first", [False, True])
async def test_finished_handoff_reasoning_stops_streaming_before_workflow_finishes(
    app, observed, finish_first
):
    run, observer, projection = observed
    native_id = uuid4()
    stage = current_model_stage.set(ModelStage("implementation", run.id, 1))
    try:
        await observer.on_chat_model_start(
            {}, [[HumanMessage(content="Inspect before verification.")]], run_id=native_id
        )
    finally:
        current_model_stage.reset(stage)

    async def consume(payload, sequence):
        await projection.consume(
            {
                "method": "messages",
                "seq": sequence,
                "params": {"data": (payload, {"run_id": str(native_id)})},
            }
        )

    await consume(
        {
            "event": "content-block-delta",
            "index": 0,
            "delta": {
                "type": "reasoning-delta",
                "reasoning": "The implementation is ready for checks.",
            },
        },
        1,
    )
    await projection.flush()
    before = await assistant_messages(app, run)
    if finish_first:
        await consume({"event": "message-finish"}, 2)
    await observer.on_llm_end(
        LLMResult(
            generations=[
                [
                    ChatGeneration(
                        message=AIMessage(
                            content=[
                                {
                                    "type": "reasoning",
                                    "reasoning": "The implementation is ready for checks.",
                                },
                                {"type": "text", "text": "Everything is complete."},
                            ]
                        )
                    )
                ]
            ]
        ),
        run_id=native_id,
    )
    if not finish_first:
        await consume({"event": "message-finish"}, 2)
    messages = await assistant_messages(app, run)
    assert messages[0]["status"] == "completed"
    assert [(block["type"], block["text"]) for block in messages[0]["content_blocks"]] == [
        ("reasoning", "The implementation is ready for checks.")
    ]
    assert (
        messages[0]["content_blocks"][0]["block_id"] == before[0]["content_blocks"][0]["block_id"]
    )
    assert (await app.state.runs.get(run.id)).status == "running"
    await projection.finalize()
    assert await assistant_messages(app, run) == messages
