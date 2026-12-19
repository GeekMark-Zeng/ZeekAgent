"""Conversation admission needs a model and permissions, never a mode selection."""

import pytest

from tests.api.test_settings import app as app
from tests.api.test_settings import client as client
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.runtime import (
    RunConfigurationResolver,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import TurnCreate


async def test_session_without_mode_reaches_model_validation(app):
    session = await ResourceService(app.state.connections.business).prepare_session(
        SessionCreate(workspace_id=None, execution_mode="trusted_local")
    )
    assert "mode" not in session.model_dump()
    resolver = RunConfigurationResolver(app.state.connections.business, app.state.settings)
    with pytest.raises(ServiceError) as failure:
        await resolver.prepare(
            session,
            TurnCreate(input={"content_blocks": [{"type": "text", "text": "Implement a game"}]}),
        )
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert failure.value.details["configuration_required"] == "model_ref"


async def test_settings_reject_retired_default_and_catalog_has_one_main_agent(client):
    settings = await client.get("/api/v1/service/settings")
    assert settings.status_code == 200
    assert "default_agent" not in settings.json()
    rejected = await client.patch(
        "/api/v1/service/settings",
        json={"default_agent": "retired"},
        headers={"If-Match": settings.headers["ETag"], "Idempotency-Key": "retired-mode"},
    )
    assert rejected.status_code == 422
    agents = (await client.get("/api/v1/agents")).json()["items"]
    assert [item["definition"]["name"] for item in agents] == ["zeekagent"]


async def test_mode_switch_endpoints_are_not_published(app):
    paths = app.openapi()["paths"]
    assert not any(path.endswith(("/switch-mode", "/mode-switch")) for path in paths)
