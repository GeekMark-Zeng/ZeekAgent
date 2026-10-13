"""Explicit retries preserve their turn and history while creating fresh native threads."""

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_operations import unknown
from tests.api.test_run_execution import (
    create_turn,
    wait_status,
)
from tests.api.test_run_execution import (
    running_service as running_service,
)
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.domain.runs import Run


@pytest.mark.parametrize("mode", ["ultrabuild", "deepbuild"])
async def test_explicit_retry_keeps_the_completed_development_identity(running_service, mode):
    app, client, probe, session_id = running_service
    initial = (await create_turn(client, session_id, "source", mode=mode)).json()
    source = await wait_status(client, initial["run_id"], {"succeeded", "failed"})
    assert source["status"] == "succeeded", source
    response = await client.post(
        f"/api/v1/turns/{source['turn_id']}/runs",
        headers={"Idempotency-Key": "retry"},
        json={"retry_of_run_id": source["id"]},
    )
    assert response.status_code == 202, response.text
    resumed = await wait_status(client, response.json()["run_id"], {"succeeded", "failed"})
    assert resumed["status"] == "succeeded", resumed
    assert resumed["development_id"] == source["development_id"]
    assert len(probe.requests) == 2


async def test_retry_terminal_run_preserves_turn_and_history_and_executes_once(running_service):
    _, client, probe, session_id = running_service
    initial = (
        await create_turn(client, session_id, "original", "Explain the original task")
    ).json()
    source = await wait_status(client, initial["run_id"], {"succeeded", "failed"})
    assert source["status"] == "succeeded", source
    path = f"/api/v1/turns/{source['turn_id']}/runs"
    request = {"retry_of_run_id": source["id"]}
    retried = await client.post(path, headers={"Idempotency-Key": "retry"}, json=request)
    assert retried.status_code == 202, retried.text
    assert_design_schema("RunAccepted", retried.json())
    assert retried.json()["turn_id"] == source["turn_id"]
    assert retried.json()["run_id"] != source["id"]
    assert (
        await client.post(path, headers={"Idempotency-Key": "retry"}, json=request)
    ).json() == retried.json()
    current = await wait_status(client, retried.json()["run_id"], {"succeeded", "failed"})
    assert current["status"] == "succeeded", current
    assert current["retry_of_run_id"] == source["id"]
    assert current["thread_id"] != source["thread_id"]
    assert len(probe.requests) == 2
    assert "Retry this task" in str(probe.requests[-1]["messages"][-1]["content"])
    assert "Explain the original task" in str(probe.requests[-1]["messages"])
    turn = (await client.get(f"/api/v1/turns/{source['turn_id']}")).json()
    assert turn["effective_run_id"] == current["id"]
    records = (await client.get(path)).json()["items"]
    assert {item["id"] for item in records} == {source["id"], current["id"]}
    history = (await client.get(f"/api/v1/sessions/{session_id}/messages")).json()["items"]
    assert len([message for message in history if message["role"] == "assistant"]) == 2


async def test_retry_refuses_active_source_and_wrong_turn(running_service):
    _, client, probe, session_id = running_service
    probe.hold = True
    accepted = (await create_turn(client, session_id, "held")).json()
    await probe.started.get()
    blocked = await client.post(
        f"/api/v1/turns/{accepted['turn_id']}/runs",
        headers={"Idempotency-Key": "active"},
        json={"retry_of_run_id": accepted["run_id"]},
    )
    assert blocked.status_code == 409, blocked.text
    wrong = await client.post(
        "/api/v1/turns/another-turn/runs",
        headers={"Idempotency-Key": "wrong-turn"},
        json={"retry_of_run_id": accepted["run_id"]},
    )
    assert wrong.status_code == 422, wrong.text
    assert len(probe.requests) == 1
    probe.releases[0].set()


async def test_retry_workflow_restarts_exact_version_and_requests_new_approval(
    workflow_api, approval_document
):
    _, client = workflow_api
    workflow, _, accepted = await start(client, approval_document)
    source = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert source["status"] == "waiting_input", source
    question = (await client.get(f"/api/v1/runs/{source['id']}/questions")).json()["items"][0]
    cancelled = await client.post(
        f"/api/v1/runs/{source['id']}/cancel",
        headers={"Idempotency-Key": "cancel-original", "If-Match": f'"{source["version"]}"'},
        json={"expected_version": source["version"], "expected_generation": source["generation"]},
    )
    assert cancelled.status_code == 202, cancelled.text
    await wait_status(client, source["id"], {"cancelled"})
    response = await client.post(
        f"/api/v1/turns/{source['turn_id']}/runs",
        headers={"Idempotency-Key": "workflow-retry"},
        json={"retry_of_run_id": source["id"]},
    )
    assert response.status_code == 202, response.text
    retried = await wait_status(
        client, response.json()["run_id"], {"waiting_input", "failed", "recovery_required"}
    )
    assert retried["status"] == "waiting_input", retried
    assert retried["workflow_version_id"] == workflow["current_version_id"]
    assert retried["thread_id"] != source["thread_id"]
    questions = (await client.get(f"/api/v1/runs/{retried['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["id"] != question["id"]


async def test_retry_cancelled_run_refuses_unreconciled_external_effects(running_service):
    app, client, probe, session_id = running_service
    probe.hold = True
    accepted = (await create_turn(client, session_id, "unknown-effect")).json()
    await probe.started.get()
    source = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    effect = await unknown(app, Run.model_validate(source))
    cancelled = await client.post(
        f"/api/v1/runs/{source['id']}/cancel",
        headers={"If-Match": f'"{source["version"]}"', "Idempotency-Key": "cancel-unknown"},
        json={"expected_version": source["version"], "expected_generation": source["generation"]},
    )
    assert cancelled.status_code == 202, cancelled.text
    source = await wait_status(client, source["id"], {"cancelled"})
    response = await client.post(
        f"/api/v1/turns/{source['turn_id']}/runs",
        headers={"Idempotency-Key": "unsafe-retry"},
        json={"retry_of_run_id": source["id"]},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["operation_id"] == effect.id
    assert len(probe.requests) == 1


async def test_retry_accepts_explicit_mode_and_nullable_model_override(running_service):
    app, client, _, session_id = running_service
    accepted = (await create_turn(client, session_id, "override-source")).json()
    source = await wait_status(client, accepted["run_id"], {"succeeded"})
    response = await client.post(
        f"/api/v1/turns/{source['turn_id']}/runs",
        headers={"Idempotency-Key": "plan-retry"},
        json={"retry_of_run_id": source["id"], "mode": "ultrabuild", "model_ref": None},
    )
    assert response.status_code == 202, response.text
    result = await wait_status(client, response.json()["run_id"], {"succeeded", "failed"})
    assert result["status"] == "succeeded", result
    assert (await app.state.runs.configuration(result["id"])).mode == "ultrabuild"
