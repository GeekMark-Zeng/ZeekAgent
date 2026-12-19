"""Public workflow events come from native tasks and remain stable through checkpoint resume."""

import json

from tests.api.contracts import assert_design_schema
from tests.api.test_events import request as sse_request
from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_debug import advance
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope


async def events(app, run_id):
    scope = EventScope(run_id=run_id)
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    result = []
    while True:
        batch = await app.state.events.read(scope, cursor)
        if not batch.events:
            return result
        result.extend(event for event in batch.events if event.type == "workflow.node")
        cursor = batch.cursor


async def test_native_approval_events_resume_without_duplicating_task_start(
    workflow_api, approval_document
):
    app, client = workflow_api
    workflow, _, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    before = await events(app, run["id"])
    assert [(item.payload["stage"], item.payload["status"]) for item in before] == [
        ("execute", "started"),
        ("execute", "waiting"),
    ]
    for item in before:
        assert_design_schema("ServerEvent", item.model_dump(mode="json"))
        assert item.payload["workflow_version_id"] == workflow["current_version_id"]
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "answer"},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question["id"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":true,"text":"Visible"}'}]
            },
        },
    )
    assert response.status_code == 202, response.text
    completed = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert completed["status"] == "succeeded", completed
    after = await events(app, run["id"])
    assert [(item.payload["stage"], item.payload["status"]) for item in after] == [
        ("execute", "started"),
        ("execute", "waiting"),
        ("execute", "completed"),
        ("complete", "started"),
        ("complete", "completed"),
    ]
    assert after[0].payload["native_task_id"] == after[2].payload["native_task_id"]
    assert len({item.event_id for item in after}) == len(after)
    scope = EventScope(run_id=run["id"])
    cursor = await app.state.events.start(scope, cursor=None, initial="replay")
    batch = await app.state.events.read(scope, cursor)
    cursor = batch.window.cursor(scope, before[0].sequence)
    start_response, body = await sse_request(app, query={"run_id": run["id"], "after": cursor})
    assert start_response["status"] == 200
    assert b"event: workflow.node" in body
    data = json.loads(
        next(line[6:] for line in body.decode().splitlines() if line.startswith("data: "))
    )
    assert_design_schema("ServerEvent", data)


async def test_progress_storage_failure_requires_recovery_and_reuses_completed_node(
    workflow_api, approval_document, monkeypatch
):
    app, client = workflow_api
    original = app.state.connections.business.mutate
    failed = False

    async def unavailable(method, path, key, payload, handler, **kwargs):
        nonlocal failed
        if (
            path.endswith("/workflow-events")
            and payload.get("stage") == "complete"
            and payload.get("status") == "completed"
            and not failed
        ):
            failed = True
            raise RuntimeError("Simulated event storage interruption")
        return await original(method, path, key, payload, handler, **kwargs)

    monkeypatch.setattr(app.state.connections.business, "mutate", unavailable)
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    response = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{run["version"]}"', "Idempotency-Key": "answer-storage"},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question["id"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":true,"text":"Saved"}'}]
            },
        },
    )
    assert response.status_code == 202, response.text
    stopped = await wait_status(client, run["id"], {"recovery_required", "failed", "succeeded"})
    assert stopped["status"] == "recovery_required", stopped
    assert stopped["checkpoint_sync"] == "confirmed"
    finished = await advance(client, stopped)
    assert finished["status"] == "succeeded", finished
    progress = await events(app, run["id"])
    completed = [
        event
        for event in progress
        if event.payload["stage"] == "complete" and event.payload["status"] == "completed"
    ]
    assert len(completed) == 1
    assert failed
