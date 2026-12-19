"""Completed browser evidence is recoverable without carrying old pixels into every turn."""

import base64
import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import Tool

from tests.api.test_artifacts import PNG
from tests.integration.test_models import binding
from zeekagent.adapters.engines.langgraph.context.api.context_tool_middleware import (
    ContextToolMiddleware,
)
from zeekagent.adapters.engines.langgraph.context.internal.runtime import context_tool_middleware
from zeekagent.adapters.engines.langgraph.context.internal.runtime.settled_history import (
    project_settled_history,
)
from zeekagent.adapters.storage.api.context_records import ContextRecord


def test_text_only_tool_binding_cannot_archive_images_on_a_vision_fallback():
    primary = binding("openai_chat")
    primary = primary.model_copy(
        update={"profile": primary.profile.model_copy(update={"vision": False})}
    )
    fallback = binding("openai_chat").model_copy(update={"model_ref": "vision-fallback"})
    middleware = ContextToolMiddleware(
        SimpleNamespace(),
        SimpleNamespace(),
        SimpleNamespace(),
        0,
        16384,
        configuration=SimpleNamespace(model_binding=primary, fallback_bindings=[fallback]),
    )
    request = SimpleNamespace(
        model=SimpleNamespace(metadata={"zeek_model_ref": fallback.model_ref}),
        tools=[Tool(name="read_artifact", description="Read evidence.", func=lambda value: value)],
    )
    assert not middleware.image_readback_available(request)


def history(*, failed=False):
    reference = {
        "artifact_id": "image-proof",
        "digest": "sha256:" + hashlib.sha256(PNG).hexdigest(),
        "media_type": "image/png",
    }
    result = {
        "status": "exited",
        "process_id": "owned-browser",
        "exit_code": 1 if failed else 0,
        "termination_reason": "error" if failed else "completed",
        "stdout_artifact_id": "complete-report",
        "browser": {
            "backend": "playwright_sdk",
            "error": "The required dialog remained visible." if failed else None,
            "steps": [{"artifacts": [reference], "text": "Observed tree.\n" * 500}],
        },
    }
    messages = [
        HumanMessage(content="Preserve keyboard and persistence requirements.", id="user"),
        AIMessage(
            content="Current implementation is ready for review.",
            id="call",
            tool_calls=[{"name": "run_browser", "id": "browser-call", "args": {}}],
        ),
        ToolMessage(
            id="result",
            tool_call_id="browser-call",
            status="error" if failed else "success",
            content=[
                {"type": "text", "text": json.dumps(result)},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64," + base64.b64encode(PNG).decode()},
                },
            ],
        ),
        HumanMessage(content="Correct the launch documentation only.", id="current"),
    ]
    records = {key: ContextRecord(key, 1, "digest", "old", []) for key in ("call", "result")}
    return messages, records


async def test_projection_keeps_pixels_that_the_frozen_reader_cannot_decode(monkeypatch):
    messages, records = history()
    primary = binding("openai_chat")
    primary = primary.model_copy(
        update={"profile": primary.profile.model_copy(update={"image_media_types": ["image/jpeg"]})}
    )
    from zeekagent.adapters.storage.api.context_history import InputHistory

    service = SimpleNamespace(
        history=SimpleNamespace(
            input_history=AsyncMock(return_value=InputHistory(records, None, frozenset({"old"})))
        )
    )
    observer = SimpleNamespace(context_diagnostics=[], source_aliases={}, invocation_id="owner")
    middleware = ContextToolMiddleware(
        service,
        SimpleNamespace(id="run", generation=1, session_id="session", turn_id="current"),
        observer,
        0,
        100000,
        configuration=SimpleNamespace(
            model_binding=primary,
            fallback_bindings=[],
            parent_agent_binding=None,
            task_binding=None,
            workflow_parent=None,
            execution_scope_id=None,
        ),
    )
    monkeypatch.setattr(
        context_tool_middleware,
        "publish_context_artifact",
        AsyncMock(return_value=SimpleNamespace(id="archive")),
    )
    request = SimpleNamespace(
        messages=messages,
        model=SimpleNamespace(metadata={"zeek_model_ref": primary.model_ref}),
        tools=[Tool(name="read_artifact", description="Read evidence.", func=lambda value: value)],
        override=lambda **values: SimpleNamespace(**values),
    )
    handler = AsyncMock()
    await middleware.awrap_model_call(request, handler)
    output = handler.call_args.args[0].messages
    assert any(
        isinstance(message.content, list)
        and any(
            isinstance(block, dict) and block.get("type") == "image_url"
            for block in message.content
        )
        for message in output
    )


async def project(messages, records, *, readback=True, settled=True):
    archive = AsyncMock(return_value="saved-tool-history")
    projected, saved = await project_settled_history(
        messages,
        records,
        {},
        "current",
        archive,
        settled_turns={"old"} if settled else set(),
        image_readback=readback,
    )
    return projected, saved, archive


async def test_completed_browser_history_indexes_exact_images_and_preserves_requirements():
    messages, records = history()
    original = deepcopy(messages)
    result, saved, archive = await project(messages, records)
    assert saved > 6000
    assert result[0] == original[0] and result[-1] == original[-1]
    assert "saved-tool-history" in result[1].text
    assert "image-proof" in result[1].text
    stored = json.loads(archive.call_args.args[0])
    assert "Observed tree." in stored[1]["data"]["content"]
    assert "image-proof" in stored[1]["data"]["content"]
    assert "base64" not in archive.call_args.args[0]
    assert messages == original


async def test_failed_browser_keeps_failure_inline_when_prior_pixels_become_references():
    messages, records = history(failed=True)
    original = deepcopy(messages)
    result, _, archive = await project(messages, records)
    assert result[2].status == "error"
    assert "The required dialog remained visible." in result[2].text
    assert "image-proof" in result[2].text
    assert "base64" not in result[2].text
    assert isinstance(result[2].content, str)
    archive.assert_not_awaited()
    assert messages == original


@pytest.mark.parametrize("latest_completed", [True, False])
async def test_current_phase_indexes_older_pixels_only_after_a_new_completed_observation(
    latest_completed,
):
    messages, records = history()
    records = {key: ContextRecord(key, 1, "digest", "current", []) for key in records}
    newer = deepcopy(messages[1:3])
    newer[0].id = "new-call"
    newer[0].tool_calls[0]["id"] = "new-browser-call"
    newer[1].id = "new-result"
    newer[1].tool_call_id = "new-browser-call"
    if not latest_completed:
        data = json.loads(newer[1].content[0]["text"])
        data.update(status="unknown", exit_code=None)
        newer[1].content[0]["text"] = json.dumps(data)
    for message in newer:
        records[message.id] = ContextRecord(message.id, 1, "digest", "current", [])
    messages = [*messages[:-1], *newer, messages[-1]]
    original = deepcopy(messages)
    result, _, archive = await project(messages, records, settled=False)
    assert result[0] == original[0] and result[-1] == original[-1]
    assert result[-2].content == original[-2].content
    assert "image-proof" in result[2].text
    assert isinstance(result[2].content, str) is latest_completed
    archive.assert_not_awaited()
    assert messages == original


@pytest.mark.parametrize("case", ["no_reader", "active", "current", "unknown", "wrong_digest"])
async def test_uncertain_or_unreadable_browser_history_retains_original_pixels(case):
    messages, records = history()
    if case == "current":
        records = {key: ContextRecord(key, 1, "digest", "current", []) for key in records}
    if case in {"unknown", "wrong_digest"}:
        data = json.loads(messages[2].content[0]["text"])
        if case == "unknown":
            data.update(status="unknown", exit_code=None)
        else:
            data["browser"]["steps"][0]["artifacts"][0]["digest"] = "sha256:" + "0" * 64
        messages[2].content[0]["text"] = json.dumps(data)
    result, saved, archive = await project(
        messages, records, readback=case != "no_reader", settled=case != "active"
    )
    assert result == messages and saved == 0
    archive.assert_not_awaited()
