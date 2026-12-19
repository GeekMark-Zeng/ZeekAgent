"""A managed native agent supplies validated summary data without replacing framework reducers."""

from copy import deepcopy

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_summary import (
    summarize_prefix,
)
from zeekagent.domain.context_compression import ConversationSummary


async def test_summary_bridge_preserves_originals_and_returns_structured_native_summary():
    original = [
        HumanMessage("Original constraint", id="user"),
        AIMessage("Verified result", id="answer"),
    ]
    unchanged = deepcopy(original)
    observed = []

    async def handler(messages):
        observed.extend(messages)
        return ConversationSummary(
            narrative="Original constraint",
            facts=[{"action": "Executed", "result": "Verified"}],
            constraints=[],
            open_tasks=[],
        )

    result = await summarize_prefix(original, handler)
    assert original == unchanged
    assert "Original constraint" in observed[0].text and "Verified result" in observed[0].text
    assert result.document.facts[0].result == "Verified"
    assert '"facts"' in result.message.text
    assert "summary_boundary" not in result.message.text


async def test_summary_bridge_propagates_failure_without_a_placeholder_document():
    calls = 0

    async def handler(messages):
        nonlocal calls
        calls += 1
        raise ValueError("No valid summary was returned")

    with pytest.raises(ValueError, match="No valid summary"):
        await summarize_prefix([HumanMessage("Original request")], handler)
    assert calls == 1
