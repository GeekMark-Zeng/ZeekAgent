"""Turn admission freezes effective configuration without keeping a write lock during I/O."""

import json

import pytest
from sqlalchemy import func, select

from zeekagent.adapters.engines.langgraph.agent.internal.application.runs import RunService
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.runtime import (
    RunConfigurationResolver,
)
from zeekagent.adapters.storage.internal.persistence import (
    conversation_tables as conversation_tables,
)
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate, SessionPatch
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.serialization import content_digest


@pytest.fixture
async def environment(tmp_path):
    settings = AppSettings(data_dir=tmp_path)
    connections = Connections(settings)
    await connections.open()
    assert connections.business is not None
    database = connections.business
    resources = ResourceService(database)
    session = await resources.create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
        "session",
    )
    config = {
        "settings": {"default_model_ref": "test/first", "limits": {"tool_timeout_seconds": 400}},
        "providers": {
            "test": {
                "enabled": True,
                "definition": {
                    "name": "test",
                    "protocol": "openai_chat",
                    "base_url": "https://test.example/v1",
                    "model_profiles": [
                        {
                            "name": "first",
                            "context_window_tokens": 1152,
                            "max_output_tokens": 128,
                            "vision": False,
                            "tool_calling": False,
                            "structured_output": False,
                        }
                    ],
                },
            }
        },
    }
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(config), encoding="utf-8")
    preparer = RunConfigurationResolver(database, settings)
    runs = RunService(database, settings, prepare_configuration=preparer.prepare)
    try:
        yield database, resources, session.body["id"], runs, preparer, path, config
    finally:
        await connections.close()


def turn(**fields):
    return TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}, **fields)


async def test_queued_turn_keeps_model_capabilities_and_limits_after_configuration_changes(
    environment,
):
    _, _, session_id, runs, _, path, document = environment
    accepted = await runs.create_turn(session_id, turn(), "first")
    frozen = await runs.configuration(accepted.body["run_id"])
    document["settings"]["limits"]["tool_timeout_seconds"] = 800
    document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"] = 64
    path.write_text(json.dumps(document), encoding="utf-8")
    second = await runs.create_turn(session_id, turn(), "second")
    current = await runs.configuration(second.body["run_id"])
    assert frozen.model_binding.selection_source == "service"
    assert frozen.model_binding.profile.max_output_tokens == 128
    assert frozen.limits["tool_timeout_seconds"] == 400
    assert current.model_binding.profile.max_output_tokens == 64
    assert current.limits["tool_timeout_seconds"] == 800
    stored = await runs.get(accepted.body["run_id"])
    assert stored.config_digest == content_digest(frozen.model_dump(mode="json"))
    assert (await runs.configuration(stored.id)) == frozen


async def test_idempotent_turn_replay_does_not_require_original_configuration(environment):
    _, _, session_id, runs, _, path, _ = environment
    accepted = await runs.create_turn(session_id, turn(), "same")
    path.unlink()
    assert await runs.create_turn(session_id, turn(), "same") == accepted


async def test_explicit_null_skips_session_model_at_real_turn_admission(environment):
    _, resources, session_id, runs, _, _, _ = environment
    session = await resources.get_session(session_id)
    await resources.update_session(
        session_id, SessionPatch(model_ref="missing/model"), session.version
    )
    accepted = await runs.create_turn(session_id, turn(model_ref=None), "reset")
    assert (await runs.configuration(accepted.body["run_id"])).model_ref == "test/first"


async def test_concurrent_session_change_rejects_prepared_turn_without_partial_history(environment):
    database, resources, session_id, runs, preparer, _, _ = environment

    async def racing_prepare(session, request):
        value = await preparer.prepare(session, request)
        await resources.update_session(
            session_id, SessionPatch(reasoning_effort="high"), session.version
        )
        return value

    runs.prepare_configuration = racing_prepare
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(session_id, turn(), "racing")
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert error.value.retryable
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(select(func.count()).select_from(conversation_tables.turns))
            == 0
        )


@pytest.mark.parametrize("limits", [None, [], {"tool_timeout_seconds": -1}])
async def test_invalid_runtime_limits_cannot_silently_fall_back_to_defaults(environment, limits):
    database, _, session_id, runs, _, path, document = environment
    document["settings"]["limits"] = limits
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ServiceError) as error:
        await runs.create_turn(session_id, turn(), "invalid")
    assert error.value.code == ErrorCode.INVALID_REQUEST
    async with database.engine.connect() as connection:
        assert (
            await connection.scalar(select(func.count()).select_from(conversation_tables.turns))
            == 0
        )
