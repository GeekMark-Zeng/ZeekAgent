"""Workflow HTTP runs share durable queues, questions, and checkpoint continuation."""

import json

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflows import create
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def workflow_api(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        yield app, client


async def start(client, document, *, key="run", debug=False):
    created = await create(client, document, enabled=True)
    assert created.status_code == 201, created.text
    workflow = created.json()
    session = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "workflow-session"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
    ).json()
    result = await client.post(
        f"/api/v1/workflows/{workflow['id']}/runs",
        headers={"Idempotency-Key": key},
        json={
            "version_id": workflow["current_version_id"],
            "session_id": session["id"],
            "input": {"topic": "topic"},
            "debug": debug,
        },
    )
    assert result.status_code == 202, result.text
    assert_design_schema("RunAccepted", result.json())
    return workflow, session, result.json()


async def test_workflow_rechecks_live_workspace_scope_after_admission(
    workflow_api, approval_document, monkeypatch
):
    app, client = workflow_api
    driver = app.state.dispatcher.driver
    workflows = driver.workflow_versions.workflows
    read = workflows.get

    async def moved(identifier):
        resource = await read(identifier)
        if not driver.controls:
            return resource
        source = resource.source.model_copy(
            update={"scope": "workspace_zeek", "scope_id": "other-workspace"}
        )
        return resource.model_copy(update={"source": source})

    monkeypatch.setattr(workflows, "get", moved)
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(
        client, accepted["run_id"], {"waiting_input", "failed", "recovery_required"}
    )
    assert run["status"] == "failed"
    assert "outside this workspace" in run["reason"]
    assert run["checkpoint_ref"] is None
    assert (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"] == []


async def test_model_free_workflow_waits_for_json_answer_and_completes_from_checkpoint(
    workflow_api, approval_document
):
    app, client = workflow_api
    workflow, session, accepted = await start(client, approval_document)
    run = await wait_status(
        client, accepted["run_id"], {"waiting_input", "failed", "recovery_required"}
    )
    assert run["status"] == "waiting_input", run
    assert run["workflow_version_id"] == workflow["current_version_id"]
    assert run["checkpoint_sync"] == "confirmed"
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 1
    schema = questions[0]["input_schema"]["x-zeek-workflow-resume-schema"]
    assert schema["properties"]["approved"]["type"] == "boolean"
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "answer", "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "answer",
            "question_id": questions[0]["id"],
            "expected_generation": run["generation"],
            "input": {
                "content_blocks": [
                    {
                        "type": "text",
                        "text": json.dumps({"approved": True, "text": "Workflow completed"}),
                    }
                ]
            },
        },
    )
    assert response.status_code == 202, response.text
    completed = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert completed["status"] == "succeeded", completed
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    outputs = [
        message
        for message in history
        if message["role"] == "assistant" and message["agent_name"] == "workflow"
    ]
    assert len(outputs) == 1
    assert json.loads(outputs[0]["content_blocks"][0]["text"]) == {"text": "Workflow completed"}
    assert (await app.state.runs.configuration(run["id"])).model_binding is None


async def test_invalid_workflow_answer_is_rejected_without_resolving_question(
    workflow_api, approval_document
):
    _, client = workflow_api
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(
        client, accepted["run_id"], {"waiting_input", "failed", "recovery_required"}
    )
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "bad-answer", "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "answer",
            "question_id": question["id"],
            "expected_generation": run["generation"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":"yes","text":"invalid"}'}]
            },
        },
    )
    assert response.status_code == 422
    current = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    assert current["status"] == "pending"


async def test_waiting_workflow_survives_service_restart_and_answers_once(
    tmp_path, approval_document
):
    settings = AppSettings(data_dir=tmp_path)
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        _, session, accepted = await start(client, approval_document)
        run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
        assert run["status"] == "waiting_input", run
        question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
        checkpoint = run["checkpoint_ref"]
    restarted = create_app(settings)
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        assert current["status"] == "waiting_input", current
        assert current["checkpoint_ref"] == checkpoint
        body = {
            "kind": "answer",
            "question_id": question["id"],
            "expected_generation": current["generation"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":true,"text":"Recovered"}'}]
            },
        }
        headers = {"Idempotency-Key": "recovered-answer", "If-Match": f'"{current["version"]}"'}
        response = await client.post(f"/api/v1/runs/{run['id']}/inputs", headers=headers, json=body)
        assert response.status_code == 202, response.text
        repeated = await client.post(f"/api/v1/runs/{run['id']}/inputs", headers=headers, json=body)
        assert repeated.json() == response.json()
        completed = await wait_status(
            client, run["id"], {"succeeded", "failed", "recovery_required"}
        )
        assert completed["status"] == "succeeded", completed
        history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
        output = [message for message in history if message["agent_name"] == "workflow"]
        assert len(output) == 1
        assert json.loads(output[0]["content_blocks"][0]["text"]) == {"text": "Recovered"}


async def test_cancelling_waiting_workflow_releases_session_queue(workflow_api, approval_document):
    _, client = workflow_api
    workflow, session, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    request = {
        "version_id": workflow["current_version_id"],
        "session_id": session["id"],
        "input": {"topic": "next"},
    }
    queued = await client.post(
        f"/api/v1/workflows/{workflow['id']}/runs",
        headers={"Idempotency-Key": "queued"},
        json=request,
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "queued"
    cancelled = await client.post(
        f"/api/v1/runs/{run['id']}/cancel",
        headers={"Idempotency-Key": "cancel", "If-Match": f'"{run["version"]}"'},
        json={"expected_version": run["version"], "expected_generation": run["generation"]},
    )
    assert cancelled.status_code == 202, cancelled.text
    final = await wait_status(client, run["id"], {"cancelled", "failed"})
    assert final["status"] == "cancelled", final
    next_run = await wait_status(client, queued.json()["run_id"], {"waiting_input", "failed"})
    assert next_run["status"] == "waiting_input", next_run
