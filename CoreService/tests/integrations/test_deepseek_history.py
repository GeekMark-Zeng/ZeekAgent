"""Native message conversion keeps the actual reasoning required for tool continuation."""

from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.modules.capabilities.models.internal.integrations.sdk_worker_deepseek import (
    managed_deepseek_class,
)


class NativeModel:
    def _convert_input(self, value):
        return SimpleNamespace(to_messages=lambda: value)

    def _get_request_payload(self, value, *, stop=None, **kwargs):
        return {
            "messages": [
                {"role": "assistant" if item.type == "ai" else "user", "content": item.text}
                for item in value
            ]
        }


def test_tool_continuation_preserves_reasoning_without_changing_tool_identity():
    assistant = AIMessage(
        content="",
        additional_kwargs={"reasoning_content": "Actual saved reasoning"},
        tool_calls=[{"name": "read_file", "args": {"path": "app.py"}, "id": "read-1"}],
    )
    messages = [
        HumanMessage(content="Inspect only."),
        assistant,
        ToolMessage(content="Saved result", tool_call_id="read-1"),
    ]
    payload = managed_deepseek_class(NativeModel)()._get_request_payload(messages)
    assert payload["messages"][1]["reasoning_content"] == "Actual saved reasoning"
    assert messages[1].tool_calls[0]["id"] == "read-1"
    assert payload["messages"][0]["content"] == "Inspect only."


def test_missing_reasoning_is_not_fabricated():
    assistant = AIMessage(content="Saved answer.")
    payload = managed_deepseek_class(NativeModel)()._get_request_payload([assistant])
    assert "reasoning_content" not in payload["messages"][0]


def test_saved_reasoning_blocks_are_preserved_for_continuation():
    assistant = AIMessage(
        content=[
            {"type": "reasoning", "reasoning": "First saved part. "},
            {"type": "reasoning", "reasoning": "Second saved part."},
        ]
    )
    payload = managed_deepseek_class(NativeModel)()._get_request_payload([assistant])
    assert payload["messages"][0]["reasoning_content"] == "First saved part. Second saved part."


def test_incomplete_reasoning_blocks_do_not_become_invented_history():
    assistant = AIMessage(content=[{"type": "reasoning", "reasoning": None}])
    payload = managed_deepseek_class(NativeModel)()._get_request_payload([assistant])
    assert "reasoning_content" not in payload["messages"][0]
