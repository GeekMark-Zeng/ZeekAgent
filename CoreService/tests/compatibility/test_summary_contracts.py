"""Verify native summary boundaries and complete source delivery before service integration."""

from copy import deepcopy

from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime


class SummaryInput(BaseCallbackHandler):
    def __init__(self):
        self.messages = []

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.messages.extend(messages)


async def test_native_summary_keeps_a_complete_tool_group_and_delivers_the_oldest_source():
    capture = SummaryInput()
    model = FakeMessagesListChatModel(
        responses=[AIMessage(content="The original decision was retained.")], callbacks=[capture]
    )
    original = [
        HumanMessage("OLDEST_IMPORTANT_DECISION " + "historical detail " * 1000, id="old-user"),
        AIMessage("Original outcome", id="old-answer"),
        HumanMessage("Current request", id="recent-user"),
        AIMessage(
            "",
            tool_calls=[
                {"id": "a", "name": "read", "args": {}},
                {"id": "b", "name": "read", "args": {}},
            ],
            id="calls",
        ),
        ToolMessage("First result", tool_call_id="a", id="result-a"),
        ToolMessage("Second result", tool_call_id="b", id="result-b"),
    ]
    messages = deepcopy(original)
    middleware = SummarizationMiddleware(
        model, trigger=("messages", 1), keep=("messages", 2), trim_tokens_to_summarize=None
    )
    update = await middleware.abefore_model({"messages": messages}, Runtime())
    assert update is not None
    compressed = add_messages(messages, update["messages"])
    assert [message.id for message in compressed[1:]] == ["calls", "result-a", "result-b"]
    assert "The original decision was retained." in compressed[0].text
    assert "OLDEST_IMPORTANT_DECISION" in capture.messages[0][0].text
    assert "historical detail " * 1000 in capture.messages[0][0].text
    assert original == messages


async def test_native_summary_can_summarize_a_selected_prefix_with_one_retained_boundary():
    marker = HumanMessage("Current user turn boundary", id="boundary")
    selected = [
        HumanMessage("Original goal", id="goal"),
        AIMessage("Completed result", id="result"),
    ]
    model = FakeMessagesListChatModel(
        responses=[AIMessage(content='{"facts":[{"action":"completed","result":"verified"}]}')]
    )
    middleware = SummarizationMiddleware(
        model, trigger=("messages", 1), keep=("messages", 1), trim_tokens_to_summarize=None
    )
    inputs = [*deepcopy(selected), marker]
    update = await middleware.abefore_model({"messages": inputs}, Runtime())
    assert update is not None
    compressed = add_messages(inputs, update["messages"])
    assert len(compressed) == 2
    assert compressed[-1] == marker
    assert '"facts"' in compressed[0].text
    assert all(message.id not in {"goal", "result"} for message in compressed)
