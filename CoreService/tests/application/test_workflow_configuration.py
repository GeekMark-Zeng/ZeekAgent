"""Workflow configuration does not require unused conversational model stages."""

import pytest

from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from tests.session_seeds import seed_session
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Session
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.modules.execution.internal.configuration.runtime import RunConfigurationResolver
from zeekagent.modules.execution.internal.runtime.collaboration_policy import (
    check_collaboration_tool,
)


async def prepare(app, client, require_model, *, conversation=False):
    response = await seed_session(
        client,
        headers={"Idempotency-Key": "workflow-session"},
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
        },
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
        conversation=conversation,
    )


async def test_model_free_workflow_has_permissions_without_a_fabricated_model(app, client):
    configuration = await prepare(app, client, False)
    assert configuration.model_binding is None
    assert configuration.model_ref is None
    assert configuration.tool_permissions is not None
    assert configuration.agent_binding.definition.name == "zeekagent"
    permissions = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
    assert permissions.agent.permission == configuration.agent_binding.definition.permission
    assert permissions.agent.allowed_tools == configuration.agent_binding.definition.tools
    assert {"read_file", "write_file", "run_shell"} <= set(permissions.agent.allowed_tools)
    assert configuration.intent_binding is None
    assert configuration.task_binding is None
    assert not configuration.task_scope_required
    assert configuration.development_id is None


async def test_conversation_defers_task_admission_and_allows_checked_workflows(app, client):
    configuration = await prepare(app, client, False, conversation=True)
    assert configuration.task_scope_required
    assert configuration.development_id is None
    check_collaboration_tool(configuration, "run_workflow")


async def test_inherited_workflow_agent_still_requires_a_main_model(app, client):
    with pytest.raises(ServiceError) as error:
        await prepare(app, client, True)
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert error.value.details["configuration_required"] == "model_ref"
