"""Explicit previews are source-frozen, idempotent, and affect only later admitted runs."""

import json

import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.models.internal.integrations.models import ModelFactory


@pytest.fixture
async def compression(running_service):
    app, client, probe, session = running_service
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["settings"]["context"] = {"automatic_compression": False, "recent_turns": 1}
    # History setup needs catalog headroom; capacity boundaries have separate tests.
    config["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        32768 + config["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    path.write_text(json.dumps(config), encoding="utf-8")
    for key, text in [("old", "ORIGINAL_REQUIREMENT"), ("recent", "RECENT_REQUIREMENT")]:
        probe.outputs.append(json_stream(decision("question")))
        created = await create_turn(client, session, key, text=text)
        # This fixture prepares history; concurrent disk load is not the behavior under test.
        await wait_status(client, created.json()["run_id"], {"succeeded"}, timeout_seconds=20)
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        calls.append(payload)
        value = {
            "narrative": "Retained original decision",
            "facts": [],
            "constraints": [],
            "open_tasks": [],
        }
        content = (
            json_stream(value)
            if payload.get("response_format")
            else tool_stream([("ConversationSummary", value)])
        )
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=content.encode()
        )

    previous = app.state.manual_compression.model.factory
    app.state.manual_compression.model.factory = ModelFactory(
        app.state.credentials, previous.authorize, transport=httpx2.MockTransport(respond)
    )
    context = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    url = f"/api/v1/sessions/{session}/context/compressions"
    version = context["version"]
    headers = {"If-Match": f'"{version}"', "Idempotency-Key": "preview"}
    body = {"action": "preview", "expected_context_version": version}
    return app, client, probe, session, context, calls, url, headers, body


async def test_preview_apply_preserves_observation_and_history_and_reuses_exact_summary(
    compression,
):
    app, client, probe, session, observed, calls, url, headers, body = compression
    history_url = f"/api/v1/sessions/{session}/messages"
    before = (await client.get(history_url)).json()["items"]
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    assert_design_schema("CompressionResult", response.json())
    assert preview["source_message_ids"] == [item["id"] for item in before[:2]]
    assert preview["usage"]["total_tokens"] is None
    assert preview["usage"]["source"] == "unavailable"
    assert len(calls) == 1
    assert (await client.post(url, json=body, headers=headers)).json() == response.json()
    assert len(calls) == 1
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert applied.status_code == 200, applied.text
    assert_design_schema("CompressionResult", applied.json())
    assert applied.json()["context"]["kind"] == "projection"
    assert applied.json()["effective_at"] == "next_turn"
    assert (await client.get(history_url)).json()["items"] == before
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    window = await client.get(f"/api/v1/sessions/{session}/context/window")
    assert window.status_code == 200, window.text
    assert any(item["code"] == "context_summary_reused" for item in window.json()["diagnostics"])
    assert len(calls) == 1
    created = await create_turn(client, session, "later")
    await wait_status(client, created.json()["run_id"], {"succeeded"})
    actual = json.dumps(probe.requests[-1])
    assert "Retained original decision" in actual
    raw_users = json.dumps(
        [message for message in probe.requests[-1]["messages"] if message["role"] == "user"]
    )
    assert "ORIGINAL_REQUIREMENT" not in raw_users
    assert "ORIGINAL_REQUIREMENT" in actual
    assert "task_history" in actual
    assert "RECENT_REQUIREMENT" in actual


async def test_persisted_preview_can_be_applied_after_service_recreation(compression):
    from zeekagent.adapters.engines.langgraph.context.internal.application import manual_compression

    app, client, _, _, _, calls, url, headers, body = compression
    preview = (await client.post(url, json=body, headers=headers)).json()["preview"]
    old = app.state.manual_compression
    app.state.manual_compression = manual_compression.ManualCompressionService(
        old.artifacts, old.resolver, old.model
    )
    request = {**body, "action": "apply", "preview_id": preview["id"]}
    first = await client.post(url, json=request, headers={**headers, "Idempotency-Key": "apply"})
    assert first.status_code == 200, first.text
    again = await client.post(
        url, json=request, headers={**headers, "Idempotency-Key": "another-apply"}
    )
    assert again.json() == first.json()
    assert len(calls) == 1


@pytest.mark.parametrize("large", [False, True])
async def test_preview_compresses_closed_history_on_both_sides_of_an_unfinished_group(
    compression, monkeypatch, large
):
    from zeekagent.adapters.storage.internal.application.history import HistoryService
    from zeekagent.domain.resources import ContentBlock

    app, client, _, session, _, calls, url, headers, body = compression
    history_url = f"/api/v1/sessions/{session}/messages"
    before = (await client.get(history_url)).json()["items"]
    async with app.state.connections.business.transaction() as transaction:
        pending = await HistoryService(app.state.connections.business).record_message(
            transaction,
            session,
            "assistant",
            [
                ContentBlock(
                    type="tool_call",
                    tool_name="write_file",
                    tool_call_id="unexecuted-proposal",
                    data={"path": "not-written.txt", "content": "Do not execute this proposal."},
                )
            ],
            turn_id=before[0]["turn_id"],
        )
        later = await HistoryService(app.state.connections.business).record_message(
            transaction,
            session,
            "assistant",
            [
                ContentBlock(
                    type="text",
                    text="A later settled observation, independent of the unresolved proposal.",
                )
            ],
            turn_id=before[0]["turn_id"],
        )
    captured_history = (await client.get(history_url)).json()["items"]
    if large:
        from zeekagent.adapters.storage.internal.application.export_capture import BoundedReader

        class SmallReader(BoundedReader):
            def __init__(self, transaction, max_bytes):
                super().__init__(transaction, 1)

        monkeypatch.setattr(
            "zeekagent.adapters.engines.langgraph.context.internal.application.compression_capture.BoundedReader",
            SmallReader,
        )
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    assert preview["source_message_ids"] == [*[item["id"] for item in before[:2]], later.id]
    assert pending.id not in preview["source_message_ids"]
    assert len(calls) == 1
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply-safe-prefix"},
    )
    assert applied.status_code == 200, applied.text
    assert (await client.get(history_url)).json()["items"] == captured_history
    assert not any(
        block.get("tool_call_id") == "unexecuted-proposal" and block["type"] == "tool_result"
        for item in captured_history
        for block in item["content_blocks"]
    )


async def test_expired_preview_is_not_applied(compression, monkeypatch):
    from datetime import datetime, timedelta

    from zeekagent.adapters.engines.langgraph.context.internal.application import (
        manual_compression as implementation,
    )

    _, client, _, _, _, _, url, headers, body = compression
    preview = (await client.post(url, json=body, headers=headers)).json()["preview"]
    after = datetime.fromisoformat(preview["expires_at"]) + timedelta(seconds=1)
    monkeypatch.setattr(implementation, "utc_now", lambda: after)
    response = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "preview_expired"


@pytest.mark.parametrize("change", ["new_turn", "clear"])
async def test_applying_a_preview_rejects_changed_context(compression, change):
    _, client, _, session, _, _, url, headers, body = compression
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    if change == "new_turn":
        created = await create_turn(client, session, "changed")
        await wait_status(client, created.json()["run_id"], {"succeeded"})
    else:
        altered = await client.post(
            f"/api/v1/sessions/{session}/context/clear",
            json={"expected_context_version": body["expected_context_version"]},
            headers={**headers, "Idempotency-Key": "clear"},
        )
        assert altered.status_code == 200, altered.text
    applied = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "apply"},
    )
    assert applied.status_code == 412, applied.text


@pytest.mark.parametrize("kind", ["image", "tool"])
@pytest.mark.parametrize("large", [False, True])
async def test_text_summary_models_can_quote_historical_media_and_tool_groups(
    compression, monkeypatch, kind, large
):
    from tests.api.test_artifacts import PNG
    from zeekagent.adapters.storage.internal.application.history import HistoryService
    from zeekagent.domain.artifacts import ArtifactUploadMetadata
    from zeekagent.domain.resources import ContentBlock

    app, client, _, session, _, calls, url, headers, body = compression
    database = app.state.connections.business
    history = (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"]
    if kind == "image":
        artifact = await app.state.artifacts.upload(
            PNG, "image/png", ArtifactUploadMetadata(session_id=session), "summary-image"
        )
        records = [("assistant", [ContentBlock(type="image", artifact_id=artifact.body["id"])])]
    else:
        records = [
            (
                "assistant",
                [
                    ContentBlock(
                        type="tool_call",
                        tool_call_id="quoted",
                        tool_name="read_file",
                        data={"path": "example.txt"},
                    )
                ],
            ),
            (
                "tool",
                [
                    ContentBlock(
                        type="tool_result", tool_call_id="quoted", text="Quoted historical result"
                    )
                ],
            ),
        ]
    identifiers = []
    async with database.transaction() as transaction:
        for role, blocks in records:
            record = await HistoryService(database).record_message(
                transaction, session, role, blocks, turn_id=history[0]["turn_id"]
            )
            identifiers.append(record.id)
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text())
    profile = config["providers"]["test"]["definition"]["model_profiles"][0]
    profile["vision"] = profile["tool_calling"] = False
    path.write_text(json.dumps(config))
    if large:
        from zeekagent.adapters.engines.langgraph.context.internal.application import (
            compression_capture as implementation,
        )
        from zeekagent.adapters.storage.internal.application.export_capture import BoundedReader

        class SmallReader(BoundedReader):
            def __init__(self, transaction, max_bytes):
                super().__init__(transaction, 1)

        monkeypatch.setattr(implementation, "BoundedReader", SmallReader)
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    assert set(identifiers) <= set(response.json()["preview"]["source_message_ids"])
    assert calls
    quoted = json.dumps([call["messages"] for call in calls])
    assert "iVBORw0KGgo" not in quoted
    assert (artifact.body["id"] if kind == "image" else "Quoted historical result") in quoted
