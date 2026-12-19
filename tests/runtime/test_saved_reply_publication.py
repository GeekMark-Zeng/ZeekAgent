"""Saved reasoning must not be mistaken for an already published final reply."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_publication import (
    publish_saved_reply,
)
from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_stage import (
    ModelStage,
    authorize_delivery,
    current_model_stage,
)
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.domain.errors import ServiceError


async def saved_reply(observed, *, streaming=False):
    run, observer, projection = observed
    native_id = uuid4()
    token = current_model_stage.set(ModelStage("implementation", run.id, run.generation))
    try:
        await observer.on_chat_model_start({}, [[HumanMessage(content="hi")]], run_id=native_id)
    finally:
        current_model_stage.reset(token)
    reply = AIMessage(
        content=[
            {"type": "reasoning", "reasoning": "Reply naturally to the greeting."},
            {"type": "text", "text": "Hello! How can I help?"},
        ],
        additional_kwargs={"zeek_workflow_stage": "implementation"},
    )
    if streaming:
        await projection.consume(
            {
                "method": "messages",
                "seq": 1,
                "params": {
                    "data": [
                        {
                            "event": "content-block-delta",
                            "index": 0,
                            "delta": {
                                "type": "reasoning",
                                "reasoning": "Reply naturally to the greeting.",
                            },
                        },
                        {"run_id": str(native_id)},
                    ]
                },
            }
        )
        await projection.flush()
    await observer.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=reply)]]), run_id=native_id
    )
    if not streaming:
        await projection.finalize()
    state = {"messages": [reply], "zeek_workflow_stage": "delivery", "execution_finished": True}
    state["zeek_delivery"] = authorize_delivery(state, run, tasks_required=False)
    return state, reply


async def test_reasoning_only_handoff_publishes_one_reply_without_regeneration(app, observed):
    run, observer, _ = observed
    state, _ = await saved_reply(observed)
    before = await assistant_messages(app, run)
    assert [block["type"] for block in before[0]["content_blocks"]] == ["reasoning"]
    await publish_saved_reply(state, run, observer)
    await publish_saved_reply(state, run, observer)
    after = await assistant_messages(app, run)
    assert after[0] == before[0]
    assert len(after) == 2
    assert [(block["type"], block["text"]) for block in after[1]["content_blocks"]] == [
        ("text", "Hello! How can I help?")
    ]
    assert after[1]["source_ids"] == [before[0]["id"]]
    assert len(observer.calls) == 1


@pytest.mark.parametrize("legacy_timing", [False, True])
async def test_live_reasoning_handoff_publishes_before_outer_graph_finalization(
    app, observed, legacy_timing
):
    run, observer, projection = observed
    state, _ = await saved_reply(observed, streaming=True)
    if legacy_timing:
        history = HistoryService(observer.journal.database)
        original = await history.get_message(
            state["messages"][0].additional_kwargs["zeek_workflow_output"]["message_id"]
        )
        async with observer.journal.database.transaction() as transaction:
            await history.update_message(
                transaction,
                original.id,
                [
                    original.content_blocks[0].model_copy(
                        update={"data": {"reasoning_timing": {"fragment_count": 2}}}
                    )
                ],
                original.status,
            )
    before = await assistant_messages(app, run)
    assert before[0]["status"] == "streaming"
    assert [block["type"] for block in before[0]["content_blocks"]] == ["reasoning"]
    await publish_saved_reply(state, run, observer)
    await publish_saved_reply(state, run, observer)
    await projection.finalize()
    after = await assistant_messages(app, run)
    assert len(after) == 1
    assert after[0]["id"] == before[0]["id"]
    assert after[0]["status"] == "completed"
    assert after[0]["content_blocks"][0] == before[0]["content_blocks"][0]
    assert [(block["type"], block["text"]) for block in after[0]["content_blocks"]] == [
        ("reasoning", "Reply naturally to the greeting."),
        ("text", "Hello! How can I help?"),
    ]
    assert len(observer.calls) == 1


@pytest.mark.parametrize("streaming", [False, True])
async def test_different_saved_reasoning_still_blocks_publication(app, observed, streaming):
    run, observer, _ = observed
    state, reply = await saved_reply(observed, streaming=streaming)
    before = await assistant_messages(app, run)
    reply.content[0]["reasoning"] = "Different observed reasoning."
    with pytest.raises(ServiceError, match="different published result"):
        await publish_saved_reply(state, run, observer)
    assert await assistant_messages(app, run) == before


async def test_replay_cannot_replace_a_derived_reply_with_different_text(app, observed):
    run, observer, _ = observed
    state, reply = await saved_reply(observed)
    await publish_saved_reply(state, run, observer)
    before = await assistant_messages(app, run)
    reply.content[1]["text"] = "A different final reply."
    with pytest.raises(ServiceError, match="different published result"):
        await publish_saved_reply(state, run, observer)
    assert await assistant_messages(app, run) == before


async def test_retired_timing_exception_does_not_mask_unrelated_reasoning_metadata(app, observed):
    run, observer, _ = observed
    state, _ = await saved_reply(observed, streaming=True)
    history = HistoryService(observer.journal.database)
    original = await history.get_message(
        state["messages"][0].additional_kwargs["zeek_workflow_output"]["message_id"]
    )
    block = original.content_blocks[0]
    data = dict(block.data or {})
    data["provider_metadata"] = "Different source content"
    async with observer.journal.database.transaction() as transaction:
        await history.update_message(
            transaction,
            original.id,
            [block.model_copy(update={"data": data})],
            original.status,
        )
    before = await assistant_messages(app, run)
    with pytest.raises(ServiceError, match="different published result"):
        await publish_saved_reply(state, run, observer)
    assert await assistant_messages(app, run) == before
