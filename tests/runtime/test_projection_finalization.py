"""Model completion cannot race pending native event projection."""

import asyncio
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.runtime.test_graph_stream import app as app
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed


async def completed_model(observer):
    identifier = uuid4()
    await observer.on_chat_model_start({}, [[HumanMessage(content="Hello")]], run_id=identifier)
    output = AIMessage(id="native-final", content="ABC")
    await observer.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=output)]]), run_id=identifier
    )
    return identifier, output


def event(identifier, sequence, payload):
    return {
        "method": "messages",
        "seq": sequence,
        "params": {"data": [payload, {"run_id": str(identifier)}]},
    }


async def test_final_message_drains_pending_chunks_before_sealing(app, observed):
    run, observer, projection = observed
    identifier, output = await completed_model(observer)
    for sequence, value in enumerate(["A", "B"]):
        await projection.consume(
            event(
                identifier,
                sequence,
                {
                    "event": "content-block-delta",
                    "index": 0,
                    "delta": {"type": "text-delta", "text": value},
                },
            )
        )
    await projection.consume(event(identifier, 2, output))
    await projection.finalize()
    messages = await assistant_messages(app, run)
    assert len(messages) == 1
    assert messages[0]["status"] == "completed"
    assert messages[0]["content_blocks"][0]["text"] == "ABC"


async def test_finalize_serializes_with_inflight_final_message(app, observed, monkeypatch):
    run, observer, projection = observed
    identifier, output = await completed_model(observer)
    entered, release = asyncio.Event(), asyncio.Event()
    original = observer.streams.append

    async def delayed_append(attempt_id, fragments):
        entered.set()
        await release.wait()
        return await original(attempt_id, fragments)

    monkeypatch.setattr(observer.streams, "append", delayed_append)
    consume = asyncio.create_task(projection.consume(event(identifier, 1, output)))
    await asyncio.wait_for(entered.wait(), 5)
    finish = asyncio.create_task(projection.finalize())
    await asyncio.wait({finish}, timeout=0.25)
    release.set()
    await asyncio.wait_for(asyncio.gather(consume, finish), 5)
    messages = await assistant_messages(app, run)
    assert len(messages) == 1
    assert messages[0]["status"] == "completed"
    assert messages[0]["content_blocks"][0]["text"] == "ABC"


async def test_native_finish_before_model_callback_completes_message_before_graph_finalization(
    app, observed
):
    run, observer, projection = observed
    identifier = uuid4()
    await observer.on_chat_model_start({}, [[HumanMessage(content="Hello")]], run_id=identifier)
    for sequence, value in enumerate(["A", "B"]):
        await projection.consume(
            event(
                identifier,
                sequence,
                {
                    "event": "content-block-delta",
                    "index": 0,
                    "delta": {"type": "text-delta", "text": value},
                },
            )
        )
    await projection.consume(event(identifier, 2, {"event": "message-finish"}))
    assert (await assistant_messages(app, run))[0]["status"] == "streaming"

    await observer.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=AIMessage(content="ABC"))]]),
        run_id=identifier,
    )

    messages = await assistant_messages(app, run)
    assert messages[0]["status"] == "completed"
    assert messages[0]["content_blocks"][0]["text"] == "ABC"


async def test_model_callback_does_not_seal_before_queued_native_chunks_drain(app, observed):
    run, observer, projection = observed
    identifier, _ = await completed_model(observer)
    for sequence, value in enumerate(["A", "B", "C"]):
        await projection.consume(
            event(
                identifier,
                sequence,
                {
                    "event": "content-block-delta",
                    "index": 0,
                    "delta": {"type": "text-delta", "text": value},
                },
            )
        )
    assert (await assistant_messages(app, run))[0]["status"] == "streaming"
    await projection.consume(event(identifier, 3, {"event": "message-finish"}))
    await projection.consume(
        event(
            identifier,
            4,
            {
                "event": "content-block-delta",
                "index": 0,
                "delta": {"type": "text-delta", "text": "duplicate"},
            },
        )
    )
    messages = await assistant_messages(app, run)
    assert messages[0]["status"] == "completed"
    assert messages[0]["content_blocks"][0]["text"] == "ABC"
