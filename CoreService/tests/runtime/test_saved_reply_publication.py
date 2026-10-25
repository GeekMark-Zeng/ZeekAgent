"""Saved reasoning must not be mistaken for an already published final reply."""

from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from tests.api.test_events import app as app
from tests.runtime.test_graph_stream import assistant_messages
from tests.runtime.test_graph_stream import observed as observed
from zeekagent.domain.errors import ServiceError
from zeekagent.runtime.delivery_publication import publish_saved_reply
from zeekagent.runtime.delivery_stage import ModelStage, authorize_delivery, current_model_stage


async def saved_reply(observed):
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
    await observer.on_llm_end(
        LLMResult(generations=[[ChatGeneration(message=reply)]]), run_id=native_id
    )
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


async def test_different_saved_reasoning_still_blocks_publication(app, observed):
    run, observer, _ = observed
    state, reply = await saved_reply(observed)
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
