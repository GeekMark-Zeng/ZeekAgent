"""Malformed browser recipes get actionable feedback without executing inferred arguments."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage

from zeekagent.adapters.engines.langgraph.execution.api.task_errors import TaskModelFailure
from zeekagent.adapters.engines.langgraph.execution.api.tool_argument_recovery import (
    recover_tool_arguments,
)


@pytest.mark.parametrize("registered", [True, False])
async def test_browser_brace_suggestion_is_scoped_and_requires_native_reissue(registered):
    calls = [
        {
            "arguments": {"function": "() => ({saved:true})", "expected": {"saved": True}},
            "requirement": "saved progress survives",
            "tool": "browser_verify_expression",
        },
        {"tool": "browser_reload", "arguments": {}},
    ]
    recipe = {"entry_path": "index.html", "input_paths": ["index.html"], "calls": calls}
    raw = json.dumps(recipe)
    invalid = raw.replace('}}, "requirement"', '}, "requirement"')
    allowed = {"type": "function", "function": {"name": "run_browser"}}
    request = ModelRequest(
        model=FakeListChatModel(responses=[]), messages=[], tools=[allowed] if registered else []
    )
    count = 0

    async def handler(actual):
        nonlocal count
        count += 1
        if count == 1:
            return ModelResponse(
                result=[
                    AIMessage(
                        content="",
                        invalid_tool_calls=[{"name": "run_browser", "args": invalid, "id": "bad"}],
                    )
                ]
            )
        feedback = json.loads(actual.messages[-1].text.split("instructions:\n")[-1])[0]
        if registered:
            assert feedback["suggested_arguments"] == recipe
            assert feedback["insert_closing_brace_at"] == raw.index('}, "requirement"')
            assert "arguments" not in feedback
            assert actual.tools == [allowed]
        else:
            assert "suggested_arguments" not in feedback
            assert feedback["arguments"] == invalid and not actual.tools
            return ModelResponse(result=[AIMessage(content="")])
        return ModelResponse(
            result=[
                AIMessage(
                    content="",
                    tool_calls=[{"name": "run_browser", "args": recipe, "id": "reviewed"}],
                )
            ]
        )

    if registered:
        result = await recover_tool_arguments(request, handler)
        assert count == 2 and result.result[0].tool_calls[0]["id"] == "reviewed"
    else:
        with pytest.raises(TaskModelFailure):
            await recover_tool_arguments(request, handler)
        assert count == 3
