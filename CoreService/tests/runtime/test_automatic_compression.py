"""Automatic native summaries preserve history and actual model-input provenance."""

import asyncio
import json

import pytest

from tests.api.test_artifacts import PNG
from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import messages, tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.application.artifacts import ArtifactService
from zeekagent.application.context_pins import ContextPinService
from zeekagent.application.contexts import ContextService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.context_pins import ContextPinsUpdate
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import TurnCreate
from zeekagent.runtime.context_summary_projection import restore_summary_sources
from zeekagent.runtime.model_observer import ModelObserver


@pytest.mark.parametrize("with_image", [False, True, "window"])
async def test_automatic_summary_is_an_actual_call_and_preserves_full_history(
    execution, with_image
):
    runs, driver, session, requests, path, configuration = execution
    driver.capacity = asyncio.Semaphore(1)
    configuration["settings"]["context"] = {"trigger_fraction": 0.01, "recent_turns": 1}
    if with_image == "window":
        profile = configuration["providers"]["test"]["definition"]["model_profiles"][0]
        del profile["max_input_tokens"]
        profile.update(context_window_tokens=32768, max_output_tokens=16384)
    path.write_text(json.dumps(configuration), encoding="utf-8")
    blocks = [{"type": "text", "text": "Original requirement " * 400}]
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
    history = await messages(runs, session)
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
    await asyncio.wait_for(driver.execute(await runs.claim("second")), 20)
    assert (await runs.get(second.id)).status == "succeeded"
    assert len(requests) == 3
    if with_image is True:
        quoted = json.dumps(requests[1]["messages"])
        assert "iVBORw0KGgo" not in quoted
        assert image_id in quoted
        assert "Image reference" in quoted

    assert (await messages(runs, session))[:2] == history
    final = await ContextService(runs.database).get(session_id=session)
    if with_image == "window":
        assert final.context_window_tokens == 32768
        assert final.max_output_tokens == 16384 and final.max_input_tokens == 16384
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
    records = {item["id"]: Message.model_validate(item) for item in await messages(runs, session)}
    config = await runs.configuration(second.id)
    artifacts = ArtifactService(runs.database, driver.settings)
    retained = await restore_summary_sources(
        [compressed],
        artifacts=artifacts,
        session_id=session,
        records=records,
        pinned=set(),
        observer=observer,
        profile=config.model_binding.profile,
    )
    assert retained == [compressed]
    assert {item.id for item in observer.input_source_groups[compressed.id]} == {
        item["id"] for item in history
    }
    expanded = await restore_summary_sources(
        [compressed],
        artifacts=artifacts,
        session_id=session,
        records=records,
        pinned={history[0]["id"]},
        observer=observer,
        profile=config.model_binding.profile,
    )
    assert [item.id for item in expanded] == [item["id"] for item in history]
    assert "Original requirement " * 400 in expanded[0].text
    assert len(requests) == 3

    configuration["settings"]["context"]["trigger_fraction"] = 0.99
    path.write_text(json.dumps(configuration), encoding="utf-8")
    third = await accept(runs, session, "third")
    await asyncio.wait_for(driver.execute(await runs.claim("third")), 20)
    assert (await runs.get(third.id)).status == "succeeded"
    assert len(requests) == 4
    assert "Original requirement retained" in json.dumps(requests[-1]["messages"])
    assert "Original requirement " * 400 not in json.dumps(requests[-1]["messages"])
    reused_context = await ContextService(runs.database).get(session_id=session)
    assert any(item.code == "context_summary_reused" for item in reused_context.diagnostics)
    await ContextPinService(runs.database, artifacts).replace(
        session, ContextPinsUpdate(message_ids=[history[0]["id"]]), 1, "restore-original"
    )
    fourth = await accept(runs, session, "fourth")
    await driver.execute(await runs.claim("fourth"))
    assert (await runs.get(fourth.id)).status == "succeeded"
    actual = json.dumps(requests[-1]["messages"])
    assert "Original requirement " * 400 in actual
    if with_image is True:
        assert "iVBORw0KGgo" in actual
