"""Native model commands keep the response when replacing the model-input prefix."""

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_state_update import (
    replace_model_context,
)


class ReplacePrefix(AgentMiddleware):
    async def awrap_model_call(self, request, handler):
        projected = [HumanMessage("Stored summary", id="summary"), request.messages[-1]]
        response = await handler(request.override(messages=projected))
        return replace_model_context(response, projected)


async def test_native_context_command_preserves_the_fresh_response_and_persists_replacement():
    model = FakeMessagesListChatModel(responses=[AIMessage("Fresh answer", id="fresh")])
    agent = create_agent(
        model, tools=[], middleware=[ReplacePrefix()], checkpointer=InMemorySaver()
    )
    original = [
        HumanMessage("Old goal", id="old"),
        AIMessage("Old answer", id="old-answer"),
        HumanMessage("New goal", id="new"),
    ]
    config = {"configurable": {"thread_id": "context-replacement"}}
    result = await agent.ainvoke({"messages": original}, config)
    assert [message.id for message in result["messages"]] == ["summary", "new", "fresh"]
    assert result["messages"][-1].text == "Fresh answer"
    state = await agent.aget_state(config)
    assert [message.id for message in state.values["messages"]] == ["summary", "new", "fresh"]
    assert [message.id for message in original] == ["old", "old-answer", "new"]
