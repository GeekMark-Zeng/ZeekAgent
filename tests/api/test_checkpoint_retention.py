"""Retention preserves live executions, replay pins, and native graph dependencies."""

import asyncio
import json
from datetime import timedelta

import httpx
import httpx2
import pytest
from langgraph.checkpoint.base import empty_checkpoint

from tests.api.test_run_execution import ProviderProbe, create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.integration.test_models import binding
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    checkpoint_config,
)
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import CheckpointRef
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app
from zeekagent.service.internal.application.checkpoint_retention import CheckpointRetention


@pytest.fixture
async def history(running_service):
    app, client, _, session = running_service
    accepted = await create_turn(client, session, "source")
    run = await wait_status(client, accepted.json()["run_id"], {"succeeded"})
    points = (await client.get(f"/api/v1/sessions/{session}/checkpoints")).json()["items"]
    old = min(points, key=lambda point: point["superstep"])
    service = CheckpointRetention(app.state.connections.business, app.state.connections.saver, 2)
    return app, client, run, old, service


async def preview(client, run, point, key="preview"):
    return await client.post(
        f"/api/v1/runs/{run['id']}/resume-previews",
        json={"expected_generation": run["generation"], "checkpoint_ref": point["checkpoint_ref"]},
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": key},
    )


async def test_unprotected_checkpoint_expires_without_resurrectable_pending_writes(history):
    app, client, run, old, service = history
    saver = app.state.connections.saver
    config = checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
    previous = await saver.aget_tuple(config)
    assert previous.pending_writes
    result = await service.prune()
    assert result.removed > 0
    assert await saver.aget_tuple(config) is None
    assert (await preview(client, run, old)).status_code == 410
    assert (
        await saver.aget_tuple(
            checkpoint_config(CheckpointRef.model_validate(run["checkpoint_ref"]))
        )
        is not None
    )
    await saver.aput(config, previous.checkpoint, previous.metadata, {})
    assert (await saver.aget_tuple(config)).pending_writes == []


async def test_frozen_replay_keeps_its_checkpoint_and_can_execute_after_retention(
    history, monkeypatch
):
    app, client, run, old, service = history
    response = await preview(client, run, old)
    assert response.status_code == 201, response.text
    frozen = response.json()
    result = await service.prune()
    assert result.removed > 0
    assert (
        await app.state.connections.saver.aget_tuple(
            checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
        )
        is not None
    )
    response = await client.post(
        f"/api/v1/runs/{run['id']}/resume",
        json={
            "action": "replay",
            "expected_generation": run["generation"],
            "expected_version": run["version"],
            "checkpoint_ref": old["checkpoint_ref"],
            "preview_id": frozen["id"],
            "impact_digest": frozen["impact_digest"],
        },
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "replay"},
    )
    assert response.status_code == 202, response.text
    final = await wait_status(
        client, response.json()["run_id"], {"succeeded", "failed", "recovery_required"}
    )
    assert final["status"] == "succeeded", final
    assert "mode" not in final and "mode" not in run
    assert final["development_id"] == run["development_id"]
    source_config = await app.state.runs.configuration(run["id"])
    replay_config = await app.state.runs.configuration(final["id"])
    assert replay_config.development_epoch == source_config.development_epoch + 1
    future = utc_now() + timedelta(days=1)
    monkeypatch.setattr(
        "zeekagent.service.internal.application.checkpoint_retention.utc_now",
        lambda: future,
    )
    await service.prune()
    assert (
        await app.state.connections.saver.aget_tuple(
            checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
        )
        is not None
    )


async def test_waiting_input_thread_is_retained_in_full(running_service):
    app, client, probe, session = running_service
    probe.outputs.append(tool_stream([("ask_user", {"prompt": "Continue?"})]))
    accepted = await create_turn(client, session, "question")
    run = await wait_status(
        client, accepted.json()["run_id"], {"waiting_input", "failed", "succeeded"}
    )
    assert run["status"] == "waiting_input", run
    path = f"/api/v1/sessions/{session}/checkpoints"
    before = (await client.get(path)).json()["items"]
    result = await CheckpointRetention(
        app.state.connections.business, app.state.connections.saver, 1
    ).prune()
    assert result.removed == 0
    assert run["thread_id"] in result.skipped_threads
    assert (await client.get(path)).json()["items"] == before


async def test_preview_cannot_pin_a_checkpoint_deleted_during_capture(history, monkeypatch):
    _, client, run, old, service = history
    from zeekagent.adapters.engines.langgraph.agent.internal.application import replays as replays

    original = replays.freeze_replay_input

    async def capture_then_prune(*args, **kwargs):
        result = await original(*args, **kwargs)
        assert (await service.prune()).removed > 0
        return result

    monkeypatch.setattr(replays, "freeze_replay_input", capture_then_prune)
    response = await preview(client, run, old)
    assert response.status_code == 410, response.text


async def test_expired_unused_preview_releases_its_checkpoint_dependency(history, monkeypatch):
    app, client, run, old, service = history
    response = await preview(client, run, old)
    assert response.status_code == 201
    future = utc_now() + timedelta(days=1)
    monkeypatch.setattr(
        "zeekagent.service.internal.application.checkpoint_retention.utc_now",
        lambda: future,
    )
    assert (await service.prune()).removed > 0
    assert (
        await app.state.connections.saver.aget_tuple(
            checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
        )
        is None
    )


async def test_namespace_head_keeps_its_parent_checkpoint_with_visible_reason(history):
    app, client, run, old, service = history
    saver = app.state.connections.saver
    child = empty_checkpoint()
    child_config = {
        "configurable": {"thread_id": run["thread_id"], "checkpoint_ns": "child:retention"}
    }
    saved = await saver.aput(
        child_config,
        child,
        {"source": "loop", "step": 0, "parents": {"": old["checkpoint_ref"]["checkpoint_id"]}},
        {},
    )
    assert (await service.prune()).removed > 0
    assert await saver.aget_tuple(saved) is not None
    assert (
        await saver.aget_tuple(
            checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
        )
        is not None
    )
    points = (await client.get(f"/api/v1/sessions/{run['session_id']}/checkpoints")).json()["items"]
    retained = next(item for item in points if item["checkpoint_ref"] == old["checkpoint_ref"])
    assert "retention:subgraph_parent" in retained["protected_by"]


async def test_native_branch_point_is_retained_with_visible_reason(history):
    app, client, run, old, service = history
    saver = app.state.connections.saver
    config = checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
    parent = await saver.aget_tuple(config)
    for _ in range(2):
        child = {**parent.checkpoint, "id": empty_checkpoint()["id"]}
        await saver.aput(config, child, parent.metadata, {})
    assert (await service.prune()).removed > 0
    assert await saver.aget_tuple(config) is not None
    points = (await client.get(f"/api/v1/sessions/{run['session_id']}/checkpoints")).json()["items"]
    retained = next(item for item in points if item["checkpoint_ref"] == old["checkpoint_ref"])
    assert "retention:branch_point" in retained["protected_by"]


@pytest.mark.parametrize("condition", ["schema", "delta", "format", "missing_parent"])
async def test_unvalidated_checkpoint_storage_is_preserved(history, monkeypatch, condition):
    app, _, run, old, service = history
    saver = app.state.connections.saver
    config = checkpoint_config(CheckpointRef.model_validate(old["checkpoint_ref"]))
    if condition == "schema":
        monkeypatch.setattr(
            "zeekagent.adapters.storage.internal.persistence.checkpoint_retention.SUPPORTED_SQLITE_SAVER",
            "unvalidated",
        )
        with pytest.raises(ServiceError) as error:
            await service.prune()
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    elif condition == "delta":
        point = await saver.aget_tuple(config)
        await saver.aput(
            config,
            point.checkpoint,
            {**point.metadata, "counters_since_delta_snapshot": {"messages": (1, 1)}},
            {},
        )
        result = await service.prune()
        assert result.removed == 0 and run["thread_id"] in result.skipped_threads
    elif condition == "format":
        point = await saver.aget_tuple(config)
        await saver.aput(config, {**point.checkpoint, "v": 999}, point.metadata, {})
        result = await service.prune()
        assert result.removed == 0 and run["thread_id"] in result.skipped_threads
    else:
        child = empty_checkpoint()
        await saver.aput(
            {"configurable": {"thread_id": run["thread_id"], "checkpoint_ns": "child:unknown"}},
            child,
            {"source": "loop", "step": 0, "parents": {"": "missing-parent"}},
            {},
        )
        result = await service.prune()
        assert result.removed == 0 and run["thread_id"] in result.skipped_threads
    assert await saver.aget_tuple(config) is not None


async def test_service_maintenance_applies_configured_checkpoint_retention(tmp_path):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {
                    "default_model_ref": "test/test-model",
                    "limits": {"checkpoints_per_thread": 2},
                },
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        ),
        encoding="utf-8",
    )
    probe = ProviderProbe()
    app = create_app(
        AppSettings(data_dir=tmp_path, events={"retention_check_seconds": 1}),
        model_transport=httpx2.MockTransport(probe.handle),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            response = await seed_session(
                client,
                json={"workspace_id": None, "execution_mode": "trusted_local"},
                headers={"Idempotency-Key": "session"},
            )
            assert response.status_code == 201, response.text
            session = response.json()["id"]
            accepted = await create_turn(client, session, "source")
            await wait_status(client, accepted.json()["run_id"], {"succeeded"})
            async with asyncio.timeout(5):
                while True:
                    points = (await client.get(f"/api/v1/sessions/{session}/checkpoints")).json()[
                        "items"
                    ]
                    if any("retention:namespace_head" in item["protected_by"] for item in points):
                        break
                    await asyncio.sleep(0.02)
            assert len(probe.requests) == 1
            assert app.state.settings.limits.checkpoints_per_thread == 2
