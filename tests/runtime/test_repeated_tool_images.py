"""Keep exact screenshot pixels once per request without changing durable observations."""

import base64
import hashlib
import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.tool_context_projection import (
    project_tool_messages,
)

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


async def project(messages, **options):
    publish = AsyncMock()
    result, _ = await project_tool_messages(
        messages,
        artifacts=None,
        session_id="session",
        max_chars=2000,
        publish=publish,
        file_page_fits=lambda _: True,
        **options,
    )
    publish.assert_not_awaited()
    return result


@pytest.mark.parametrize("tool", ["read_artifact", "run_browser"])
async def test_seen_pixels_leave_unrelated_requests_and_return_on_explicit_readback(tool):
    digest = "sha256:" + hashlib.sha256(base64.b64decode(PIXELS)).hexdigest()
    evidence = {"artifact_id": "image", "digest": digest, "media_type": "image/png"}
    first = exchange("first", tool=tool)
    if tool == "run_browser":
        first[1].status = "error"
        payload = {
            "status": "exited",
            "exit_code": 1,
            "termination_reason": "error",
            "browser": {"backend": "playwright_sdk", "steps": [{"artifacts": [evidence]}]},
        }
    else:
        payload = evidence
    first[1].content[0]["text"] = json.dumps(payload)
    original = deepcopy(first)
    judgment = AIMessage(
        id="observed-reply",
        content="Image `image`: the next button overlaps the board.",
        tool_calls=[{"name": "read_file", "args": {"path": "layout.css"}, "id": "inspect"}],
    )
    unrelated = [judgment, ToolMessage(content="CSS observation", tool_call_id="inspect")]
    assert await project(first, image_readback=True) == original
    projected = await project([*first, *unrelated], image_readback=True)
    assert PIXELS not in str(projected)
    assert evidence["digest"] in projected[1].text and "image" in projected[1].text
    assert json.loads(projected[1].text)["cited_visual_observations"] == [
        {"message_id": "observed-reply", "artifact_ids": ["image"], "quote": judgment.text}
    ]
    assert projected[1].status == original[1].status and projected[2:] == unrelated
    recheck = exchange("recheck")
    recheck[1].content[0]["text"] = json.dumps(evidence)
    again = await project([*first, *unrelated, *recheck], image_readback=True)
    assert again[-2:] == recheck and PIXELS not in str(again[:-2])
    assert first == original


@pytest.mark.parametrize("text", ["", "I will inspect the related stylesheet next."])
async def test_another_tool_call_does_not_prove_an_image_has_been_reviewed(text):
    group = exchange("unreviewed")
    group[1].content[0]["text"] = json.dumps(
        {
            "artifact_id": "image",
            "digest": "sha256:" + hashlib.sha256(base64.b64decode(PIXELS)).hexdigest(),
            "media_type": "image/png",
        }
    )
    messages = [
        *group,
        AIMessage(
            content=text,
            tool_calls=[{"id": "read-source", "name": "read_file", "args": {"path": "style.css"}}],
        ),
        ToolMessage(content="Stylesheet", tool_call_id="read-source"),
    ]
    assert await project(messages, image_readback=True) == messages


async def test_a_visual_finding_releases_only_the_referenced_image():
    first, second = (
        exchange("desktop"),
        exchange("mobile", pixels=base64.b64encode(b"mobile" * 500).decode()),
    )
    for group, identifier in ((first, "artifact_desktop"), (second, "artifact_mobile")):
        group[0].tool_calls[0]["args"]["artifact_id"] = identifier
        url = group[1].content[1]["image_url"]["url"]
        group[1].content[0]["text"] = json.dumps(
            {
                "artifact_id": identifier,
                "media_type": "image/png",
                "digest": "sha256:"
                + hashlib.sha256(base64.b64decode(url.split(",")[1])).hexdigest(),
            }
        )
    messages = [
        *first,
        *second,
        AIMessage(
            content="artifact_desktop: the dialog overlaps the toolbar.",
            tool_calls=[{"id": "inspect", "name": "read_file", "args": {"path": "layout.css"}}],
        ),
        ToolMessage(content="Stylesheet", tool_call_id="inspect"),
    ]
    projected = await project(messages, image_readback=True)
    assert "archived_images" in projected[1].text
    assert projected[3] == second[1]
    assert projected[4:] == messages[4:]


async def test_seen_pixels_remain_if_reference_or_readback_cannot_restore_the_exact_image():
    group = exchange("first")
    group[1].content[0]["text"] = json.dumps(
        {
            "artifact_id": "different-artifact",
            "digest": "sha256:" + "a" * 64,
            "media_type": "image/png",
        }
    )
    messages = [*group, AIMessage(content="The button is visible.")]
    assert await project(messages, image_readback=True) == messages
    assert await project(messages, image_readback=False) == messages


async def test_consecutive_image_reads_keep_distinct_originals_together_for_comparison():
    first = exchange("before")
    second = exchange("after", pixels=base64.b64encode(b"different pixels" * 128).decode())
    for call, result in (first, second):
        block = result.content[1]["image_url"]
        digest = hashlib.sha256(base64.b64decode(block["url"].split(",", 1)[1])).hexdigest()
        call.tool_calls[0]["args"]["artifact_id"] = result.tool_call_id
        result.content[0]["text"] = json.dumps(
            {
                "artifact_id": result.tool_call_id,
                "media_type": "image/png",
                "digest": "sha256:" + digest,
            }
        )
    messages = [*first, *second]
    assert await project(messages, image_readback=True) == messages
    compared = [*messages, AIMessage(content="Both boards fit, but the second hides the controls.")]
    compact = await project(compared, image_readback=True)
    assert all("archived_images" in compact[i].text for i in (1, 3))
    assert all("cited_visual_observations" not in json.loads(compact[i].text) for i in (1, 3))
    assert compact[-1] == compared[-1]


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
        "browser",
        "read",
        "latest",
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
        "detail",
        "media",
        "remote",
        "invalid",
        "unpaired",
        "ambiguous",
        "error",
        "metadata",
        "unknown",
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
