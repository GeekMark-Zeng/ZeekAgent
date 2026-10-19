"""Reply guidance changes model context without changing execution or durable history."""

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from zeekagent.runtime.conversation_guidance import ConversationGuidanceMiddleware


@pytest.mark.parametrize("with_system", [True, False])
@pytest.mark.parametrize("pending", [True, False])
async def test_reply_contract_is_last_without_changing_messages_tools_or_original_context(
    with_system, pending
):
    user = HumanMessage(content="Write the implementation; reply in Spanish.")
    internal = HumanMessage(
        content="Verification report: passed.",
        additional_kwargs={"zeek_runtime_context": "verification_repair"},
    )
    messages = [user, internal]
    system = SystemMessage(content="Existing project constraints.") if with_system else None
    tools = [{"name": "read_file"}]
    request = ModelRequest(
        model=FakeListChatModel(responses=[]),
        messages=messages,
        tools=tools,
        system_message=system,
    )
    original = system.model_dump() if system else None

    async def handler(projected):
        assert projected.messages[: len(messages)] == messages
        assert len(projected.messages) == len(messages) + int(pending)
        if pending:
            notice = projected.messages[-1]
            assert notice.additional_kwargs["zeek_runtime_context"] == "progress_reply"
            assert "one or two sentences" in notice.text
        assert projected.tools == tools
        assert projected.system_message is not None
        blocks = projected.system_message.content_blocks
        assert len(blocks) == (2 if with_system else 1)
        assert blocks[-1]["text"].startswith("Reply contract for this model call")
        assert ("intermediate user update" in blocks[-1]["text"]) is pending
        if system:
            assert blocks[0]["text"] == system.text
        return ModelResponse(result=[AIMessage(content="The focused check is next.")])

    guidance = ConversationGuidanceMiddleware(pending_verification=pending)
    for _ in range(2):
        await guidance.awrap_model_call(request, handler)
    assert request.messages == messages
    assert (system.model_dump() if system else None) == original


@pytest.mark.parametrize("pending", [True, False])
async def test_resumed_context_replaces_or_removes_only_the_old_progress_request(pending):
    user = HumanMessage(content="Internal progress request is a phrase in my actual request.")
    stale = HumanMessage(
        content="Obsolete service progress guidance.",
        additional_kwargs={"zeek_runtime_context": "progress_reply"},
    )
    original = [user, stale]

    async def handler(projected):
        assert projected.messages[0] == user
        assert stale not in projected.messages
        assert len(projected.messages) == 1 + int(pending)
        if pending:
            assert "continue the authorized work" in projected.messages[-1].text
        return ModelResponse(result=[AIMessage(content="Recorded progress.")])

    await ConversationGuidanceMiddleware(pending_verification=pending).awrap_model_call(
        ModelRequest(model=FakeListChatModel(responses=[]), messages=original), handler
    )
    assert original == [user, stale]
