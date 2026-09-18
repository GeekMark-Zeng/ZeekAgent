"""Workflow configuration does not require unused conversational model stages."""

import pytest

from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from tests.session_seeds import seed_session
from zeekagent.configuration.runtime import RunConfigurationResolver
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Session
from zeekagent.domain.runs import TurnCreate


async def prepare(app, client, require_model):
    response = await seed_session(
        client,
        headers={"Idempotency-Key": "workflow-session"},
        json={"workspace_id": None, "execution_mode": "trusted_local"},
    )
    assert response.status_code == 201
    session = Session.model_validate(response.json())
    resolver = RunConfigurationResolver(
        app.state.connections.business, app.state.workflows.catalog.settings
    )
    return await resolver.prepare(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Execute a workflow."}]}),
        require_model=require_model,
        conversation=False,
    )


async def test_model_free_workflow_has_permissions_without_a_fabricated_model(app, client):
    configuration = await prepare(app, client, False)
    assert configuration.model_binding is None
    assert configuration.model_ref is None
    assert configuration.tool_permissions is not None
    assert configuration.agent_binding.definition.name == "build"
    assert configuration.intent_binding is None
    assert configuration.subagent_bindings == []


async def test_inherited_workflow_agent_still_requires_a_main_model(app, client):
    with pytest.raises(ServiceError) as error:
        await prepare(app, client, True)
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert error.value.details["configuration_required"] == "model_ref"
