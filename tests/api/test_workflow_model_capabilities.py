"""Inherited model capabilities are checked before a workflow enters the queue."""

import json

import pytest

from tests.api.test_run_execution import running_service as running_service
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflows import create
from tests.application.test_workflow_dependencies import agent_document as agent_document


@pytest.mark.parametrize("tools", [["read_file"], ["start_agent_task", "read_file"]])
async def test_inherited_model_without_tools_rejects_tool_workflow_before_admission(
    running_service, agent_document, tools
):
    app, client, _, session_id = running_service
    path = app.state.agents.catalog.settings.data_dir / "config.yaml"
    configuration = json.loads(path.read_text(encoding="utf-8"))
    configuration["providers"]["test"]["definition"]["model_profiles"][0].update(
        tool_calling=False,
        structured_output=True,
    )
    path.write_text(json.dumps(configuration), encoding="utf-8")
    agent_document["nodes"]["draft"]["tools"] = tools
    workflow = await create(client, agent_document, enabled=True)
    assert workflow.status_code == 201, workflow.text
    response = await client.post(
        f"/api/v1/workflows/{workflow.json()['id']}/runs",
        headers={"Idempotency-Key": "no-tools"},
        json={
            "version_id": workflow.json()["current_version_id"],
            "session_id": session_id,
            "input": {"topic": "test"},
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "model_capability_unsupported"
