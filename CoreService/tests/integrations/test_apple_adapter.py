"""Apple adapter contract with a session double; native hardware is accepted separately."""

import json
from types import SimpleNamespace

import pytest
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_apple import apple_model


class ChatContract(BaseChatModel):
    max_tokens: int = 128

    @property
    def _llm_type(self):
        return "apple-contract-double"

    def _generate(self, *args, **kwargs):
        raise AssertionError("The adapter must own the generation path.")


class Sessions:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = 0

    def __call__(self, *, instructions):
        owner = self

        class Session:
            def generate(self, prompt, **options):
                owner.calls.append((instructions, prompt, options))
                content = owner.responses.pop(0)
                if isinstance(content, Exception):
                    raise content
                return SimpleNamespace(
                    content=content,
                    is_structured=not isinstance(content, str),
                    tool_calls=None,
                    finish_reason="stop",
                )

            def close(self):
                owner.closed += 1

        return Session()


def model(sessions, **parameters):
    return apple_model(ChatContract, {"max_tokens": 128, **parameters}, {}, sessions)


async def test_apple_preserves_complete_history_and_releases_the_session():
    sessions = Sessions(["Remembered"])
    result = await model(sessions).ainvoke(
        [
            SystemMessage(content="Be brief"),
            HumanMessage(content="First"),
            AIMessage(content="Prior answer"),
            HumanMessage(content="Continue"),
        ]
    )
    instructions, prompt, options = sessions.calls[0]
    assert instructions == "Be brief"
    history = json.loads(prompt.split("\n", 1)[1])
    assert [m["content"] for m in history] == ["First", "Prior answer", "Continue"]
    assert result.text == "Remembered" and result.usage_metadata is None
    assert options["max_tokens"] == 128 and sessions.closed == 1


async def test_apple_agent_tools_run_outside_the_native_session():
    sessions = Sessions(
        [
            {"kind": "tool", "text": "", "tool_name": "double", "arguments_json": '{"value":6}'},
            {"kind": "answer", "text": "Twelve", "tool_name": "", "arguments_json": "{}"},
        ]
    )
    executed = []

    def double(value: int) -> int:
        """Double a value."""
        executed.append(value)
        return value * 2

    result = await create_agent(model(sessions), tools=[double]).ainvoke(
        {"messages": [HumanMessage(content="Double six")]}
    )
    assert result["messages"][-1].text == "Twelve" and executed == [6]
    assert sessions.closed == 2
    second = sessions.calls[1][1]
    assert '"tool_call_id"' in second and '"content": "12"' in second
    assert sessions.calls[0][2]["schema"]["properties"]["tool_name"]["enum"] == ["", "double"]


async def test_apple_native_schema_keeps_user_fields():
    sessions = Sessions([{"snake_field": 4}])
    schema = {"type": "object", "properties": {"snake_field": {"type": "integer"}}}
    result = (
        await model(sessions)
        .bind(response_format={"type": "json_schema", "json_schema": {"schema": schema}})
        .ainvoke("Return JSON")
    )
    assert json.loads(result.text) == {"snake_field": 4}
    assert sessions.calls[0][2]["schema"] == schema and sessions.closed == 1


@pytest.mark.parametrize(
    "parameters,content",
    [
        ({"reasoning_effort": "high"}, "Hello"),
        ({}, [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]),
    ],
)
async def test_apple_unrepresentable_input_is_not_silently_dropped(parameters, content):
    sessions = Sessions([])
    with pytest.raises(ValueError):
        await model(sessions, **parameters).ainvoke([HumanMessage(content=content)])
    assert not sessions.calls


async def test_apple_generation_failure_releases_native_session():
    sessions = Sessions([ValueError("native failure")])
    with pytest.raises(ValueError, match="native failure"):
        await model(sessions).ainvoke("Hello")
    assert sessions.closed == 1


@pytest.mark.parametrize(
    "raw,choice",
    [
        ({"kind": "tool", "tool_name": "unknown", "arguments_json": "{}"}, "auto"),
        ({"kind": "tool", "tool_name": "selected", "arguments_json": "[]"}, "auto"),
        ({"kind": "answer", "text": "Skipped"}, "required"),
    ],
)
async def test_apple_invalid_tool_selections_cannot_escape_the_offered_contract(raw, choice):
    sessions = Sessions([raw])
    bound = model(sessions).bind_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "selected",
                    "description": "Selected tool",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
        tool_choice=choice,
    )
    with pytest.raises(ValueError):
        await bound.ainvoke("Select")
    assert sessions.closed == 1
