"""Automatic native summaries preserve history and actual model-input provenance."""

import asyncio
import json

import pytest

from tests.api.test_artifacts import PNG
from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.context.internal.runtime import context_summary_projection
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import TurnCreate


@pytest.mark.parametrize("with_image", [False, True, "window"])
async def test_automatic_summary_is_an_actual_call_and_preserves_full_history(
    execution, with_image
):
    runs, driver, session, requests, path, configuration = execution
    driver.capacity = asyncio.Semaphore(1)
    configuration["settings"]["context"] = {"recent_turns": 1}
    if with_image == "window":
        profile = configuration["providers"]["test"]["definition"]["model_profiles"][0]
        profile.update(context_window_tokens=65536, max_output_tokens=32768)
    path.write_text(json.dumps(configuration), encoding="utf-8")
    # Leave room for the tool catalog on the first turn; the inserted history below
    # deliberately exceeds the frozen input capacity and exercises actual compression.
    blocks = [{"type": "text", "text": "Original requirement " * 200}]

    async def initial(payload):
        return (
            json_stream(decision("question")) if payload.get("response_format") else chat_stream()
        )

    transport(execution, initial)
    image_id = None
    if with_image is True:
        image = await ArtifactService(runs.database, driver.settings).upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "image"
        )
        image_id = image.body["id"]
        blocks.append({"type": "image", "artifact_id": image_id})
    first = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": blocks}),
        "first",
    )
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.body["run_id"])).status == "succeeded"
    frozen = await runs.configuration(first.body["run_id"])
    async with runs.database.transaction() as transaction:
        await HistoryService(runs.database).record_message(
            transaction,
            session,
            "assistant",
            [
                ContentBlock(
                    type="text",
                    text="evidence " * (frozen.model_binding.profile.input_token_limit // 2),
                )
            ],
            turn_id=first.body["turn_id"],
        )
    history = await messages(runs, session)
    initial_count = len(requests)
    value = {
        "narrative": "Original requirement retained",
        "facts": [],
        "constraints": ["Preserve the original requirement"],
        "open_tasks": [],
    }

    async def respond(payload):
        if payload.get("response_format"):
            return json_stream(value)
        if any(
            item["function"]["name"] == "ConversationSummary" for item in payload.get("tools", [])
        ):
            return tool_stream([("ConversationSummary", value)])
        return chat_stream()

    transport(execution, respond)
    second = await accept(runs, session, "second")
    await asyncio.wait_for(driver.execute(await runs.claim("second")), 60)
    assert (await runs.get(second.id)).status == "succeeded"
    summary_requests = [
        item
        for item in requests[initial_count:]
        if item.get("response_format")
        or any(tool["function"]["name"] == "ConversationSummary" for tool in item.get("tools", []))
    ]
    assert summary_requests
    assert len(requests) == initial_count + len(summary_requests) + 1
    if with_image is True:
        quoted = json.dumps(summary_requests[0]["messages"])
        assert "iVBORw0KGgo" not in quoted
        assert image_id in quoted
        assert "Image reference" in quoted

    assert (await messages(runs, session))[: len(history)] == history
    final = await ContextService(runs.database).get(session_id=session)
    if with_image == "window":
        assert final.context_window_tokens == 65536
        assert final.max_output_tokens == 32768 and final.max_input_tokens == 32768
    diagnostic = next(item for item in final.diagnostics if item.code == "context_compressed")
    assert set(diagnostic.details["source_message_ids"]) == {item["id"] for item in history}
    assert {item["id"] for item in history} <= set(final.message_ids)
    artifact, data = await ArtifactService(runs.database, driver.settings).content(
        diagnostic.details["artifact_id"]
    )
    assert artifact.origin["run_id"] == second.id
    assert json.loads(data)["document"] == value
    assert "Original requirement retained" in json.dumps(requests[-1]["messages"])
    assert "Original requirement " * 400 not in json.dumps(requests[-1]["messages"])
    finished = await runs.get(second.id)
    checkpoint = await driver.connections.saver.aget_tuple(
        {
            "configurable": {
                "thread_id": finished.thread_id,
                "checkpoint_ns": finished.checkpoint_ref.checkpoint_ns,
                "checkpoint_id": finished.checkpoint_ref.checkpoint_id,
            }
        }
    )
    native = checkpoint.checkpoint["channel_values"]["messages"]
    compressed = next(
        item
        for item in native
        if item.additional_kwargs.get("zeek_summary_artifact") == artifact.id
    )
    observer = ModelObserver(driver.journal, final.invocation_id)
    artifacts = ArtifactService(runs.database, driver.settings)
    retained = await context_summary_projection.restore_summary_sources(
        [compressed],
        artifacts=artifacts,
        session_id=session,
        observer=observer,
    )
    assert retained == [compressed]
    assert {item.id for item in observer.input_source_groups[compressed.id]} == {
        item["id"] for item in history
    }
    path.write_text(json.dumps(configuration), encoding="utf-8")
    before_third = len(requests)
    third = await accept(runs, session, "third")
    await asyncio.wait_for(driver.execute(await runs.claim("third")), 20)
    assert (await runs.get(third.id)).status == "succeeded"
    assert len(requests) == before_third + 1
    assert "Original requirement retained" in json.dumps(requests[-1]["messages"])
    assert "Original requirement " * 400 not in json.dumps(requests[-1]["messages"])
    reused_context = await ContextService(runs.database).get(session_id=session)
    assert any(item.code == "context_summary_reused" for item in reused_context.diagnostics)


async def test_fitting_history_does_not_invoke_an_unavailable_summary_model(
    execution,
):
    runs, driver, session, requests, path, configuration = execution
    configuration["settings"]["context"] = {"recent_turns": 1}
    path.write_text(json.dumps(configuration), encoding="utf-8")

    async def initial(payload):
        return (
            json_stream(decision("question")) if payload.get("response_format") else chat_stream()
        )

    transport(execution, initial)
    first = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Original constraint " * 400}]}
        ),
        "first",
    )
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.body["run_id"])).status == "succeeded"
    history = await messages(runs, session)
    summary_calls = 0
    work_calls = 0

    async def respond(payload):
        nonlocal summary_calls, work_calls
        if payload.get("response_format") or any(
            item["function"]["name"] == "ConversationSummary" for item in payload.get("tools", [])
        ):
            summary_calls += 1
            return chat_stream().replace("Hello", "Not a summary document")
        work_calls += 1
        assert "Original constraint " * 400 in str(payload["messages"])
        return (
            tool_stream([("read_artifact", {"artifact_id": "missing"})])
            if work_calls == 1
            else chat_stream()
        )

    transport(execution, respond)
    second = await accept(runs, session, "second")
    await driver.execute(await runs.claim("second"))
    finished = await runs.get(second.id)
    assert finished.status == "succeeded"
    assert summary_calls == 0 and work_calls == 2
    assert (await messages(runs, session))[: len(history)] == history
    context = await ContextService(runs.database).get(session_id=session)
    assert not any(item.code == "context_compressed" for item in context.diagnostics)
    checkpoint = await driver.connections.saver.aget_tuple(
        {
            "configurable": {
                "thread_id": finished.thread_id,
                "checkpoint_ns": finished.checkpoint_ref.checkpoint_ns,
                "checkpoint_id": finished.checkpoint_ref.checkpoint_id,
            }
        }
    )
    assert not checkpoint.checkpoint["channel_values"].get("zeek_compression_backoff")
