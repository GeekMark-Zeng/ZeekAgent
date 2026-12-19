"""Historical runs retain their thread while isolating new execution and context records."""

import json
from pathlib import Path

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from tests.runtime.test_task_constraints import is_scope_request
from zeekagent.adapters.engines.langgraph.agent.internal.application.checkpoints import (
    CheckpointService,
)
from zeekagent.adapters.engines.langgraph.agent.internal.application.replays import ReplayService
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.replays import PreparedReplayRequest
from zeekagent.domain.run_resume import RunResume
from zeekagent.domain.runs import TurnCreate


def replay_service(execution):
    runs, driver, *_ = execution
    return ReplayService(
        runs,
        CheckpointService(runs.database, driver.connections.saver),
        WorkspaceFileService(
            runs.database,
            driver.settings,
            JobService(runs.database),
            ArtifactService(runs.database, driver.settings),
        ),
    )


async def create_replay(service, source, point, key="replay"):
    preview = await service.preview(
        source.id,
        PreparedReplayRequest(
            expected_version=source.version,
            expected_generation=source.generation,
            checkpoint_ref=point.checkpoint_ref,
        ),
        key + "-preview",
    )
    request = RunResume(
        expected_version=source.version,
        expected_generation=source.generation,
        action="replay",
        checkpoint_ref=point.checkpoint_ref,
        preview_id=preview.body["id"],
        impact_digest=preview.body["impact_digest"],
    )
    accepted = await service.resume(source.id, request, source.version, key)
    assert (await service.resume(source.id, request, source.version, key)).body == accepted.body
    return await service.runs.get(accepted.body["run_id"])


@pytest.mark.parametrize("step", [0, 1])
async def test_replay_uses_old_context_and_new_run_without_rewriting_original(execution, step):
    runs, driver, session, requests, *_ = execution

    async def respond(payload):
        return (
            json_stream(with_steering(payload, decision("question")))
            if is_scope_request(payload)
            else chat_stream()
        )

    transport(execution, respond)
    first = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    source = await runs.get(first.id)
    future = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "FUTURE_PRIVATE_CONTEXT"}]},
            development_action="continue",
            development_id=source.development_id,
        ),
        "future",
    )
    await driver.execute(await runs.claim("future"))
    service = replay_service(execution)
    page = await service.checkpoints.page(session)
    point = next(
        item for item in page.items if item.source_run_id == source.id and item.superstep == step
    )
    replay = await create_replay(service, source, point)
    assert replay.id != source.id
    assert replay.thread_id == source.thread_id
    assert replay.origin_run_id == source.id
    assert replay.turn_id != source.turn_id
    await driver.execute(await runs.claim("replay"))
    current = await runs.get(replay.id)
    assert current.status == "succeeded", current
    assert current.checkpoint_ref.config_digest == current.config_digest
    assert (await runs.get(source.id)) == source
    assert "FUTURE_PRIVATE_CONTEXT" not in json.dumps(requests[-1])
    assert "Hello" in json.dumps(requests[-1])
    context = await ContextService(runs.database).get(session_id=session)
    assert context.checkpoint_sources == [point.checkpoint_ref]
    assert (await runs.get(future.body["run_id"])).status == "succeeded"


async def test_replay_preview_rejects_active_session(execution):
    runs, driver, session, *_ = execution
    first = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    source = await runs.get(first.id)
    service = replay_service(execution)
    point = (await service.checkpoints.page(session)).items[0]
    await accept(runs, session, "busy")
    with pytest.raises(ServiceError) as error:
        await service.preview(
            source.id,
            PreparedReplayRequest(
                expected_version=source.version,
                expected_generation=source.generation,
                checkpoint_ref=point.checkpoint_ref,
            ),
            "busy-preview",
        )
    assert error.value.code == ErrorCode.SESSION_BUSY


@pytest.mark.parametrize("drift_at", ["none", "admission", "dispatch"])
async def test_replay_retains_current_copy_and_rejects_file_drift(execution, tmp_path, drift_at):
    runs, driver, _, requests, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [("write_file", {"path": "generated.txt", "content": "first"})])
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("source"))
    source = await runs.get(accepted.id)
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path) / "generated.txt"
    target.write_text("Current user edit")
    service = replay_service(execution)
    point = next(
        item for item in (await service.checkpoints.page(session)).items if item.superstep == 1
    )
    preview = await service.preview(
        source.id,
        PreparedReplayRequest(
            expected_version=source.version,
            expected_generation=source.generation,
            checkpoint_ref=point.checkpoint_ref,
        ),
        "preview",
    )
    assert "generated.txt" in preview.body["changed_paths"]
    assert preview.body["filesystem_action"] == "keep_current_copy"
    request = RunResume(
        expected_version=source.version,
        expected_generation=source.generation,
        action="replay",
        checkpoint_ref=point.checkpoint_ref,
        preview_id=preview.body["id"],
        impact_digest=preview.body["impact_digest"],
    )
    if drift_at == "admission":
        target.write_text("Drift before admission")
        with pytest.raises(ServiceError) as error:
            await service.resume(source.id, request, source.version, "admit")
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
        return
    result = await service.resume(source.id, request, source.version, "admit")
    count = len(requests)
    if drift_at == "dispatch":
        target.write_text("Drift before dispatch")
    await driver.execute(await runs.claim("replay"))
    replay = await runs.get(result.body["run_id"])
    assert replay.status == ("failed" if drift_at == "dispatch" else "succeeded"), replay
    assert target.read_text() == (
        "Drift before dispatch" if drift_at == "dispatch" else "Current user edit"
    )
    assert len(requests) == count + (0 if drift_at == "dispatch" else 1)
    assert (await runs.get(source.id)) == source


async def test_replayed_question_has_new_identity_and_resumes_only_the_new_run(execution):
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
        RunCollectionService,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.domain.runs import RunCancel, RunInputCreate

    runs, driver, session, requests, *_ = execution
    question_call = [
        ("ask_user", {"prompt": "Choose a database", "options": ["SQLite", "PostgreSQL"]})
    ]

    async def respond(payload):
        if is_scope_request(payload):
            return json_stream(with_steering(payload, decision("question")))
        return tool_stream(question_call) if len(requests) == 1 else chat_stream()

    transport(execution, respond)
    first = await accept(runs, session)
    await driver.execute(await runs.claim("source"))
    source = await runs.get(first.id)
    assert source.status == "waiting_input"
    collection = RunCollectionService(runs.database)
    old_question = (
        await collection.page(source.id, "questions", limit=50, cursor=None, snapshot_cursor=None)
    ).items[0]
    service = replay_service(execution)
    point = next(
        item
        for item in (await service.checkpoints.page(session)).items
        if item.checkpoint_ref == source.checkpoint_ref
    )
    await runs.cancel(
        source.id,
        RunCancel(expected_version=source.version, expected_generation=source.generation),
        source.version,
        "cancel-original",
    )
    await runs.finish(source.id, source.generation, "cancelled")
    source = await runs.get(source.id)
    assert source.status == "cancelled"
    replay = await create_replay(service, source, point)
    requests.clear()
    await driver.execute(await runs.claim("replay"))
    current = await runs.get(replay.id)
    assert current.status == "waiting_input", current
    question = (
        await collection.page(replay.id, "questions", limit=50, cursor=None, snapshot_cursor=None)
    ).items[0]
    assert question["id"] != old_question["id"]
    await RunInputService(runs.database).submit(
        current.id,
        RunInputCreate(
            kind="answer",
            question_id=question["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "Use PostgreSQL in the replay"}]},
        ),
        current.version,
        "answer-replay",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(replay.id)
    await driver.execute(await runs.claim("continue-replay"))
    assert (await runs.get(replay.id)).status == "succeeded"
    assert (await runs.get(source.id)) == source
    assert "Use PostgreSQL in the replay" in json.dumps(requests[-1])


@pytest.mark.parametrize("selected_generation", [1, 2])
@pytest.mark.parametrize("late_timestamp", [None, "ahead", "behind"])
async def test_replay_uses_only_guidance_effective_at_selected_generation(
    execution, monkeypatch, selected_generation, late_timestamp
):
    from tests.runtime.test_run_continuation import continuation, fail_then_resume
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.domain.runs import RunInputCreate

    boundary = RunInputService.boundary

    async def generation_boundary(self, *args, **kwargs):
        # This fixture deliberately exercises historical multi-generation checkpoints.
        # Normal scoped steering keeps its generation and file-ownership leases.
        return await boundary(self, *args, **{**kwargs, "preserve_generation": False})

    monkeypatch.setattr(RunInputService, "boundary", generation_boundary)
    runs, driver, session, requests, *_ = execution
    control = fail_then_resume(execution, monkeypatch)
    source = await accept(runs, session)
    await driver.execute(await runs.claim("first"))
    source = await runs.get(source.id)
    assert source.status == "paused"
    await RunInputService(runs.database).submit(
        source.id,
        RunInputCreate(
            kind="steer",
            expected_generation=source.generation,
            input={"content_blocks": [{"type": "text", "text": "LATER_GUIDANCE"}]},
        ),
        source.version,
        "steer",
    )
    source = await runs.get(source.id)
    await RunContinuationService(runs, driver.connections.saver).resume(
        source.id, continuation(source), source.version, "continue"
    )
    control["fail"] = False
    await driver.execute(await runs.claim("continue"))
    source = await runs.get(source.id)
    assert source.generation == 2 and source.status == "succeeded"
    service = replay_service(execution)
    points = (await service.checkpoints.page(session)).items
    point = min(
        (item for item in points if item.generation == selected_generation),
        key=lambda item: item.superstep,
    )
    if late_timestamp:
        from datetime import UTC, datetime

        read = driver.connections.saver.aget_tuple

        async def altered_timestamp(config):
            saved = await read(config)
            if (
                saved
                and saved.config.get("configurable", {}).get("checkpoint_id")
                == point.checkpoint_ref.checkpoint_id
            ):
                return saved._replace(
                    checkpoint={
                        **saved.checkpoint,
                        "ts": datetime(
                            2099 if late_timestamp == "ahead" else 1970, 1, 1, tzinfo=UTC
                        ).isoformat(),
                    }
                )
            return saved

        monkeypatch.setattr(driver.connections.saver, "aget_tuple", altered_timestamp)
    replay = await create_replay(service, source, point)
    await driver.execute(await runs.claim("replay"))
    assert (await runs.get(replay.id)).status == "succeeded"
    guidance = [
        message
        for message in requests[-1]["messages"]
        if message["role"] == "user" and "LATER_GUIDANCE" in json.dumps(message["content"])
    ]
    assert len(guidance) == (1 if selected_generation == 2 else 0)
