"""Manual previews stream large frozen histories and revalidate before publishing."""

import json

import pytest
from sqlalchemy import select

from tests.api.test_manual_compression import compression as compression
from tests.api.test_run_execution import running_service as running_service
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.job_models import (
    StructuredJobModel,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.compression_tables import compression_previews
from zeekagent.domain.context_compression import ConversationSummary
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Usage


async def test_large_preview_keeps_bodies_out_of_capture_and_applies_after_recreation(
    compression, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.context.internal.application import manual_compression

    app, client, _, session, _, _, url, headers, body = compression
    database = app.state.manual_compression.database
    history = (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"]
    text = "large preserved history " * (9 * 1024 * 1024 // 24)
    async with database.transaction() as transaction:
        old = await HistoryService(database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="OLD " + text)],
            turn_id=history[0]["turn_id"],
        )
        recent = await HistoryService(database).record_message(
            transaction,
            session,
            "assistant",
            [ContentBlock(type="text", text="RECENT " + text)],
            turn_id=history[2]["turn_id"],
        )
    config_path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(config_path.read_text())
    config["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        1048576
        + config["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    config_path.write_text(json.dumps(config))
    prompts = []

    async def summarize(self, schema, configuration, prompt, *, purpose="job"):
        assert schema is ConversationSummary
        from langchain_core.messages import HumanMessage

        from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
            estimate_input,
        )

        assert (
            estimate_input([[HumanMessage(content=prompt)]], {}).total
            < configuration.model_binding.profile.input_token_limit
        )
        assert "RECENT large preserved history" not in prompt
        prompts.append(len(prompt))
        return ConversationSummary(
            narrative="Large old history retained", facts=[], constraints=[], open_tasks=[]
        ), Usage(input_tokens=1, output_tokens=1, total_tokens=2, source="provider")

    monkeypatch.setattr(StructuredJobModel, "generate", summarize)
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    assert old.id in preview["source_message_ids"]
    assert recent.id not in preview["source_message_ids"]
    assert len(prompts) > 2
    assert preview["usage"]["total_tokens"] == 2 * len(prompts)
    async with database.engine.connect() as connection:
        capture = await connection.scalar(
            select(compression_previews.c.capture_json).where(
                compression_previews.c.id == preview["id"]
            )
        )
    assert capture["selected_text"] == ""
    assert capture["source_groups"]
    assert len(json.dumps(capture)) < 128 * 1024
    old_service = app.state.manual_compression
    app.state.manual_compression = manual_compression.ManualCompressionService(
        old_service.artifacts, old_service.resolver, old_service.model
    )
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply-large"},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["context"]["kind"] == "projection"


@pytest.mark.parametrize("change", ["none", "history"])
async def test_streaming_preview_rechecks_metadata_without_reloading_all_bodies(
    compression, monkeypatch, change
):
    from zeekagent.adapters.engines.langgraph.context.internal.application import (
        compression_capture as capture_module,
    )
    from zeekagent.adapters.storage.internal.application.export_capture import BoundedReader

    app, client, _, session, _, _, url, headers, body = compression
    database = app.state.manual_compression.database

    class SmallWholeHistoryReader(BoundedReader):
        def __init__(self, transaction, max_bytes):
            super().__init__(transaction, 1)

    monkeypatch.setattr(capture_module, "BoundedReader", SmallWholeHistoryReader)
    original = StructuredJobModel.generate
    changed = False

    async def summarize(self, schema, configuration, prompt, *, purpose="job"):
        nonlocal changed
        if not changed:
            changed = True
            if change == "history":
                async with database.transaction() as transaction:
                    await HistoryService(database).record_message(
                        transaction,
                        session,
                        "assistant",
                        [ContentBlock(type="text", text="Late result")],
                    )
        return await original(self, schema, configuration, prompt)

    monkeypatch.setattr(StructuredJobModel, "generate", summarize)
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == (200 if change == "none" else 412), response.text
    if change != "none":
        async with database.engine.connect() as connection:
            assert await connection.scalar(select(compression_previews.c.id)) is None


@pytest.mark.parametrize("boundary", ["turn_size", "recent_window"])
async def test_large_preview_does_not_bypass_retained_or_per_turn_limits(
    compression, monkeypatch, boundary
):
    from zeekagent.adapters.engines.langgraph.context.internal.application import (
        compression_capture as capture_module,
    )
    from zeekagent.adapters.engines.langgraph.context.internal.application import (
        large_compression_capture as large_module,
    )
    from zeekagent.adapters.storage.internal.application.export_capture import BoundedReader

    app, client, _, _, _, calls, url, headers, body = compression

    class SmallWholeHistoryReader(BoundedReader):
        def __init__(self, transaction, max_bytes):
            super().__init__(transaction, 1)

    monkeypatch.setattr(capture_module, "BoundedReader", SmallWholeHistoryReader)
    if boundary == "turn_size":
        monkeypatch.setattr(large_module, "TURN_BYTES", 1)
    else:
        path = app.state.settings.data_dir / "config.yaml"
        config = json.loads(path.read_text())
        config["settings"]["context"]["recent_turns"] = 20
        path.write_text(json.dumps(config))
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == (413 if boundary == "turn_size" else 200), response.text
    if boundary == "turn_size":
        assert calls == []
    else:
        assert response.json()["preview"]["source_message_ids"]
        assert calls
