"""Read evidence stays available once per request without changing durable tool history."""

import json

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from zeekagent.adapters.storage.internal.persistence.blobs import content_digest

SOURCE = "const ready = true;\n" * 150


def read_exchange(identifier, text=SOURCE, *, status="success", **changes):
    data = {
        "path": "src/controller.js",
        "digest": content_digest(text.encode()),
        "text": text,
        "start_line": 1,
        "total_lines": len(text.splitlines()),
        "next_line": None,
        **changes,
    }
    return [
        AIMessage(
            content="",
            tool_calls=[{"id": identifier, "name": "read_file", "args": {"path": data["path"]}}],
        ),
        ToolMessage(
            content=json.dumps(data), tool_call_id=identifier, name="read_file", status=status
        ),
    ]


async def project(messages):
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.review_read_context import (
        ReviewReadContext,
    )

    captured = []

    async def handler(request):
        captured.append(request)
        return ModelResponse(result=[AIMessage(content="Supported report.")])

    state = {"messages": messages}
    request = ModelRequest(model=FakeListChatModel(responses=[]), messages=messages, state=state)
    await ReviewReadContext().awrap_model_call(request, handler)
    assert len(captured) == 1
    assert state["messages"] == messages
    return captured[0]


async def test_duplicate_read_retains_one_complete_copy_and_both_tool_call_pairs():
    messages = [HumanMessage(content="Review the controller."), *read_exchange("first")]
    messages.extend(read_exchange("second"))
    messages[1].additional_kwargs = {"reasoning_content": "Saved native continuation."}
    original = [message.model_dump() for message in messages]
    request = await project(messages)
    results = [message for message in request.messages if isinstance(message, ToolMessage)]
    first, second = [json.loads(message.content) for message in results]
    assert first["retained_read_tool_call_id"] == "second"
    assert "text" not in first
    assert second["text"] == SOURCE
    assert [message.tool_call_id for message in results] == ["first", "second"]
    assert [m.model_dump() for m in request.messages if isinstance(m, AIMessage)] == [
        m.model_dump() for m in messages if isinstance(m, AIMessage)
    ]
    assert [message.model_dump() for message in messages] == original
    assert "not a new observation or a passing conclusion" in request.system_message.text


@pytest.mark.parametrize(
    "changes",
    [{"digest": content_digest(b"another version")}, {"start_line": 2, "total_lines": 151}],
)
async def test_changed_versions_and_different_pages_remain_complete(changes):
    messages = [*read_exchange("first"), *read_exchange("second", **changes)]
    request = await project(messages)
    assert [message.content for message in request.messages] == [
        message.content for message in messages
    ]


@pytest.mark.parametrize("kind", ["error", "preview", "unpaired"])
async def test_failed_previewed_or_unpaired_reads_are_not_reused(kind):
    messages = [*read_exchange("first"), *read_exchange("second")]
    if kind == "error":
        messages[-1].status = "error"
    elif kind == "preview":
        messages[-1].additional_kwargs = {"zeek_tool_preview": {"artifact_id": "preview"}}
    else:
        messages.pop(-2)
    request = await project(messages)
    assert [message.content for message in request.messages] == [
        message.content for message in messages
    ]


async def test_missing_retained_copy_after_compaction_does_not_create_a_reference():
    request = await project([HumanMessage(content="Saved summary."), *read_exchange("remaining")])
    assert json.loads(request.messages[-1].content)["text"] == SOURCE
    assert request.system_message is None


async def test_small_duplicate_pages_do_not_add_more_context_than_they_remove():
    messages = [*read_exchange("first", "x\n"), *read_exchange("second", "x\n")]
    request = await project(messages)
    assert request.messages == messages
    assert request.system_message is None


async def test_contained_page_reuses_the_complete_same_version_source_in_this_request():
    digest = content_digest(SOURCE.encode())
    page = "".join(SOURCE.splitlines(keepends=True)[50:100])
    messages = [
        *read_exchange("whole"),
        *read_exchange("page", page, digest=digest, start_line=51, total_lines=150, next_line=101),
    ]
    request = await project(messages)
    reference = json.loads(request.messages[-1].content)
    assert reference["retained_read_tool_call_id"] == "whole"
    assert reference["lines"] == [51, 100]
    assert json.loads(request.messages[1].content)["text"] == SOURCE


async def test_ambiguous_provider_call_ids_do_not_create_references():
    messages = [*read_exchange("same-id"), *read_exchange("same-id")]
    request = await project(messages)
    assert request.messages == messages
    assert request.system_message is None


@pytest.mark.parametrize("conflict", ["duplicate-result", "unexpected-metadata", "tool-name"])
async def test_artifact_references_preserve_ambiguous_or_unmodelled_results(conflict):
    messages = [*artifact_exchange("first"), *artifact_exchange("second")]
    if conflict == "duplicate-result":
        messages.append(messages[-1].model_copy())
    elif conflict == "unexpected-metadata":
        messages[1].content = json.dumps(
            {**json.loads(messages[1].content), "warning": "Check scope."}
        )
    else:
        messages[1].name = "read_file"
    request = await project(messages)
    assert request.messages == messages
    assert request.system_message is None


def artifact_exchange(identifier, text=SOURCE, *, offset=0, **changes):
    data = {
        "artifact_id": "receipt-source",
        "digest": content_digest(SOURCE.encode()),
        "text": text,
        "offset": offset,
        "total_chars": len(SOURCE),
        "next_offset": offset + len(text) if offset + len(text) < len(SOURCE) else None,
        **changes,
    }
    return [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": identifier,
                    "name": "read_artifact",
                    "args": {"artifact_id": data["artifact_id"]},
                }
            ],
        ),
        ToolMessage(content=json.dumps(data), tool_call_id=identifier, name="read_artifact"),
    ]


async def test_artifact_subpage_uses_same_request_complete_receipt_without_duplicate_bytes():
    messages = [
        *artifact_exchange("receipt"),
        *artifact_exchange("fragment", SOURCE[100:1600], offset=100),
    ]
    original = [message.model_dump() for message in messages]
    request = await project(messages)
    reference = json.loads(request.messages[-1].content)
    assert reference["retained_read_tool_call_id"] == "receipt"
    assert reference["artifact_id"] == "receipt-source"
    assert reference["offset"] == 100 and reference["end_offset"] == 1600
    assert json.loads(request.messages[1].content)["text"] == SOURCE
    assert [message.model_dump() for message in messages] == original


@pytest.mark.parametrize(
    "change",
    [
        {"artifact_id": "different-owner"},
        {"digest": content_digest(b"changed")},
        {"offset": -1},
        {"next_offset": 3},
        {"total_chars": 5},
        {"total_chars": len(SOURCE) + 1, "next_offset": len(SOURCE)},
    ],
)
async def test_artifact_identity_and_invalid_page_boundaries_never_create_references(change):
    messages = [*artifact_exchange("first"), *artifact_exchange("second", **change)]
    request = await project(messages)
    assert request.messages == messages
