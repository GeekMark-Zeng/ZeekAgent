"""Keep exact screenshot pixels once per request without changing durable observations."""

import base64
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from zeekagent.modules.context.internal.runtime.tool_context_projection import project_tool_messages

PIXELS = base64.b64encode(b"immutable screenshot pixels" * 128).decode()


def exchange(identifier, *, pixels=PIXELS, detail="high", media="image/png", tool="read_artifact"):
    value = {"artifact_id": "image", "observation": identifier}
    if tool == "run_browser":
        value.update(status="exited", exit_code=0, termination_reason="completed")
    return [
        AIMessage(
            content="",
            tool_calls=[{"id": identifier, "name": tool, "args": {"artifact_id": "image"}}],
        ),
        ToolMessage(
            content=[
                {"type": "text", "text": json.dumps(value)},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{media};base64,{pixels}", "detail": detail},
                },
            ],
            tool_call_id=identifier,
            name=tool,
        ),
    ]


async def project(messages):
    publish = AsyncMock()
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
    )
    publish.assert_not_awaited()
    return result


async def test_repeated_screenshot_readback_keeps_the_latest_pixels_and_original_tool_pairs():
    messages = [*exchange("browser", tool="run_browser"), *exchange("read"), *exchange("latest")]
    original = deepcopy(messages)
    result = await project(messages)
    for index in (1, 3):
        reference = json.loads(result[index].content[1]["text"])
        assert reference["retained_image_tool_call_id"] == "latest"
        assert reference["retained_image_block_index"] == 1
        assert reference["detail"] == "high"
        assert result[index].content[0] == original[index].content[0]
    assert result[4:] == original[4:]
    assert [item.tool_call_id for item in result if isinstance(item, ToolMessage)] == [
        "browser", "read", "latest"
    ]
    assert messages == original


async def test_repeated_pixels_do_not_remove_a_distinct_screenshot_version():
    changed = base64.b64encode(b"changed pixels" * 128).decode()
    messages = [*exchange("original"), *exchange("changed", pixels=changed), *exchange("latest")]
    result = await project(messages)
    assert result[1].content[1]["type"] == "text"
    assert result[3:] == messages[3:]
    assert result[3].content[1]["image_url"]["url"].endswith(changed)


@pytest.mark.parametrize(
    "kind",
    [
        "detail", "media", "remote", "invalid", "unpaired",
        "ambiguous", "error", "metadata", "unknown",
    ],
)
async def test_uncertain_or_different_image_observations_remain_complete(kind):
    messages = [*exchange("first"), *exchange("latest")]
    if kind == "detail":
        messages[-1].content[1]["image_url"]["detail"] = "low"
    elif kind == "media":
        messages[-1].content[1]["image_url"]["url"] = "data:image/jpeg;base64," + PIXELS
    elif kind in {"remote", "invalid"}:
        url = "https://example.test/changing.png" if kind == "remote" else "data:image/png;base64,?"
        for message in (messages[1], messages[3]):
            message.content[1]["image_url"]["url"] = url
    elif kind == "unpaired":
        messages.pop(-2)
    elif kind == "ambiguous":
        messages = [*exchange("same"), *exchange("same")]
    elif kind == "error":
        messages[-1].status = "error"
    elif kind == "metadata":
        for message in (messages[1], messages[3]):
            message.content[1]["extra_rendering_policy"] = "preserve"
    else:
        messages = [*exchange("first", tool="run_browser"), *exchange("latest", tool="run_browser")]
        for message in (messages[1], messages[3]):
            message.content[0]["text"] = json.dumps({"status": "unknown", "exit_code": None})
    original = deepcopy(messages)
    assert await project(messages) == original
    assert messages == original


async def test_missing_retained_image_after_compaction_does_not_create_a_reference():
    messages = exchange("remaining")
    assert await project(messages) == messages


async def test_tiny_duplicate_images_do_not_grow_the_request():
    messages = [*exchange("first", pixels="AA=="), *exchange("latest", pixels="AA==")]
    assert await project(messages) == messages


async def test_non_scalar_image_detail_is_preserved_without_breaking_model_dispatch():
    messages = [*exchange("first"), *exchange("latest")]
    for message in (messages[1], messages[3]):
        message.content[1]["image_url"]["detail"] = {"unknown": "rendering policy"}
    original = deepcopy(messages)
    assert await project(messages) == original


async def test_image_references_remain_stable_when_a_request_is_projected_again():
    messages = [*exchange("first"), *exchange("latest")]
    projected = await project(messages)
    assert await project(projected) == projected
