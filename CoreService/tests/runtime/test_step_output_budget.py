"""Model requests retain full native capacity across tools and saved budget observations."""

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from tests.integrations.test_models import binding
from zeekagent.domain.model_budgets import OutputBudgetPolicy
from zeekagent.modules.execution.internal.runtime.output_budget import OutputBudgetMiddleware


@pytest.mark.parametrize("tool", ["get_agent_tasks", "reply_agent_task", "accept_module_delivery"])
async def test_tools_and_saved_usage_cannot_reduce_the_model_output_capacity(tool):
    selected = binding("openai_chat")
    selected.profile.context_window_tokens = 1000000
    selected.profile.max_output_tokens = 384000
    selected.profile.reasoning = True
    selected.profile.reasoning_effort = "high"
    model = FakeMessagesListChatModel(
        responses=[],
        metadata={"zeek_model_ref": selected.model_ref},
    )
    saved = ToolMessage(content="Saved execution result", tool_call_id="completed", name=tool)
    observed = []

    async def handler(request):
        observed.append(request.model_settings["max_completion_tokens"])
        assert request.messages == [saved]
        return ModelResponse(result=[AIMessage(content="Continue from the saved result")])

    response = await OutputBudgetMiddleware([selected], OutputBudgetPolicy()).awrap_model_call(
        ModelRequest(
            model=model,
            messages=[saved],
            model_settings={"max_completion_tokens": 20480},
            state={
                "messages": [],
                "zeek_output_usage": {selected.model_ref + ":agent:implementation": 100},
            },
        ),
        handler,
    )
    assert observed == [384000]
    assert response.result[-1].text == "Continue from the saved result"
    assert selected.profile.reasoning_effort == "high"
