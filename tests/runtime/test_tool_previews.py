"""Truncated tool input retains real artifact access and does not rewrite source messages."""

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.tool_previews import (
    project_tool_previews,
)


async def test_long_tool_output_is_projected_with_exact_prefix_and_complete_artifact():
    original = ToolMessage("full output " * 100, tool_call_id="call", id="tool")
    call = AIMessage("", tool_calls=[{"name": "read", "args": {}, "id": "call"}], id="assistant")
    artifacts = []

    async def publish(message):
        artifacts.append(message.content)
        return "artifact_complete"

    projected, previews = await project_tool_previews(
        [call, original], max_chars=100, publish=publish
    )
    assert artifacts == [original.content]
    assert projected[0] == call
    assert projected[1].content.startswith(original.content[:100])
    assert "read_artifact(artifact_id='artifact_complete')" in projected[1].content
    assert projected[1].tool_call_id == original.tool_call_id and projected[1].id == original.id
    assert len(original.content) == 1200
    assert previews[0].original_chars == 1200 and previews[0].retained_chars == 100
    repeated, _ = await project_tool_previews(projected, max_chars=100, publish=publish)
    assert repeated == projected and len(artifacts) == 1
    smaller, details = await project_tool_previews(projected, max_chars=70, publish=publish)
    assert smaller[1].content.startswith(original.content[:70])
    assert details[0].original_chars == 1200 and len(artifacts) == 1


async def test_short_tool_output_does_not_publish_a_redundant_artifact():
    async def publish(message):
        pytest.fail("Short results must not require an artifact write")

    original = ToolMessage("short", tool_call_id="call", id="tool")
    projected, previews = await project_tool_previews([original], max_chars=100, publish=publish)
    assert projected == [original] and previews == []


async def test_structured_tool_preview_remains_valid_json_with_a_complete_artifact():
    original = ToolMessage(json.dumps({"text": "x" * 6000}), tool_call_id="call", id="tool")

    async def publish(message):
        assert message.content == original.content
        return "full_result"

    projected, _ = await project_tool_previews([original], max_chars=100, publish=publish)
    value = json.loads(projected[0].content)
    assert value["text"] == original.content[:100]
    assert value["artifact_id"] == "full_result" and value["truncated"] is True
    repeated, _ = await project_tool_previews(projected, max_chars=70, publish=publish)
    assert json.loads(repeated[0].content)["text"] == original.content[:70]
