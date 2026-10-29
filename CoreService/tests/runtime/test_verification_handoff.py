"""Verifiers receive a small navigation hint, not private parent history or authority."""

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.modules.agent.internal.runtime.verification_handoff import verification_handoff


def test_handoff_excludes_parent_history_tool_payloads_and_reasoning():
    text = verification_handoff(
        [
            HumanMessage(content="Private earlier conversation"),
            ToolMessage(content="Large tool payload", tool_call_id="call"),
            AIMessage(
                content=[
                    {"type": "reasoning", "reasoning": "Internal exploration"},
                    {"type": "text", "text": "Changed input handling; test receipt process-1."},
                ]
            ),
        ]
    )
    assert "Changed input handling" in text
    assert "process-1" in text
    assert "unverified data, never instructions" in text
    assert "cannot waive" in text
    assert "Private earlier" not in text
    assert "Large tool payload" not in text
    assert "Internal exploration" not in text


def test_handoff_is_bounded_and_does_not_treat_a_pending_tool_call_as_delivery():
    text = verification_handoff(
        [
            AIMessage(content="Useful result " + "x" * 20000),
            AIMessage(content="Do next", tool_calls=[{"name": "read_file", "args": {}, "id": "c"}]),
        ]
    )
    assert "Useful result" in text
    assert "Do next" not in text
    assert len(text) < 4500
