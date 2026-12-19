"""Workflow tool calls retain native identity across restart, cancellation, and parallel calls."""

import json

import pytest

from tests.api import test_run_execution as runs
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.api.test_run_workflow_tool import workflow_tool_api as workflow_tool_api
from tests.api.test_run_workflow_tool import workflow_tool_service
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_debug import advance
from tests.api.test_workflow_events import events
from tests.api.test_workflows import create
from tests.persistence.test_workflow_versions import approval_document as approval_document


async def answer(client, run_id, question_id, text):
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    response = await client.post(
        f"/api/v1/runs/{run_id}/inputs",
        headers={"Idempotency-Key": "answer-" + question_id, "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question_id,
            "input": {
                "content_blocks": [
                    {"type": "text", "text": json.dumps({"approved": True, "text": text})}
                ]
            },
        },
    )
    assert response.status_code == 202, response.text


async def test_workflow_tool_question_survives_a_full_service_restart(tmp_path, approval_document):
    async with workflow_tool_service(tmp_path, approval_document) as (
        _,
        client,
        session,
        _,
        requests,
    ):
        accepted = (await create_turn(client, session["id"], "restart-workflow")).json()
        run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
        assert run["status"] == "waiting_input", run
        question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
        assert len(requests) == 1
    async with workflow_tool_service(tmp_path, approval_document) as (
        _,
        client,
        session,
        _,
        requests,
    ):
        current = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
        assert [item["id"] for item in current] == [question["id"]]
        await answer(client, run["id"], question["id"], "AFTER RESTART")
        completed = await wait_status(
            client, run["id"], {"succeeded", "failed", "recovery_required"}
        )
        assert completed["status"] == "succeeded", completed
        assert len(requests) == 1 and "AFTER RESTART" in str(requests[0]["messages"])
        invocations = (await client.get(f"/api/v1/runs/{run['id']}/invocations")).json()["items"]
        assert len([item for item in invocations if item["kind"] == "workflow"]) == 1


async def test_workflow_catalog_does_not_change_ordinary_steering_generations(
    running_service, approval_document
):
    _, client, *_ = running_service
    assert (await create(client, approval_document, enabled=True)).status_code == 201
    selected = runs.test_steering_applies_at_the_next_boundary_without_changing_execution_identity
    await selected(running_service)


async def test_guidance_after_workflow_completion_preserves_execution_identity(workflow_tool_api):
    app, client, session, workflow, requests = workflow_tool_api
    accepted = (await create_turn(client, session["id"], "post-workflow-guide")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]

    async def guide():
        current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
        response = await client.post(
            f"/api/v1/runs/{run['id']}/inputs",
            headers={"Idempotency-Key": "after-workflow", "If-Match": f'"{current["version"]}"'},
            json={
                "kind": "steer",
                "expected_generation": current["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "AFTER COMPLETION"}]},
            },
        )
        assert response.status_code == 202, response.text

    workflow["root_callback"] = guide
    await answer(client, run["id"], question["id"], "COMPLETED ONCE")
    finished = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert finished["status"] == "succeeded", finished
    assert finished["generation"] == run["generation"]
    assert "AFTER COMPLETION" in str(requests[-1]["messages"])
    progress = await events(app, run["id"])
    assert (
        len(
            [
                item
                for item in progress
                if item.payload["status"] == "completed" and item.payload["stage"] == "complete"
            ]
        )
        == 1
    )


async def test_parallel_workflow_calls_preserve_each_input_and_native_question(workflow_tool_api):
    app, client, session, workflow, _ = workflow_tool_api
    workflow["parallel"] = True
    accepted = (await create_turn(client, session["id"], "parallel-workflows")).json()
    run = await wait_status(
        client, accepted["run_id"], {"waiting_input", "failed", "recovery_required"}
    )
    assert run["status"] == "waiting_input", run
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert len(questions) == 2
    for question in questions:
        label = (
            "WORKFLOW INPUT 0" if "WORKFLOW INPUT 0" in question["prompt"] else "WORKFLOW INPUT 1"
        )
        assert label in question["prompt"]
        await answer(client, run["id"], question["id"], label)
    completed = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert completed["status"] == "succeeded", completed
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    calls = {
        block["tool_call_id"]: block["data"]["input"]["topic"]
        for item in history
        for block in item["content_blocks"]
        if block["type"] == "tool_call"
    }
    receipts = [
        block
        for item in history
        for block in item["content_blocks"]
        if block["type"] == "tool_result"
    ]
    assert len(receipts) == 2
    for receipt in receipts:
        result = json.loads(receipt["text"])
        content = (
            await client.get(f"/api/v1/artifacts/{result['artifact_ids'][0]}/content")
        ).json()
        assert content == {"text": calls[receipt["tool_call_id"]]}
    progress = await events(app, run["id"])
    owners = {item.invocation_id for item in progress}
    assert len(owners) == 2
    assert all(
        any(
            event.invocation_id == owner and event.payload["status"] == "completed"
            for event in progress
        )
        for owner in owners
    )


async def test_cancel_waiting_workflow_tool_releases_the_session(workflow_tool_api):
    _, client, session, _, _ = workflow_tool_api
    accepted = (await create_turn(client, session["id"], "cancel-workflow")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    cancelled = await client.post(
        f"/api/v1/runs/{run['id']}/cancel",
        headers={"Idempotency-Key": "cancel-workflow", "If-Match": f'"{run["version"]}"'},
        json={"expected_version": run["version"], "expected_generation": run["generation"]},
    )
    assert cancelled.status_code == 202, cancelled.text
    assert (await wait_status(client, run["id"], {"cancelled", "failed"}))["status"] == "cancelled"
    assert (await client.get(f"/api/v1/sessions/{session['id']}")).json()["active_run_id"] is None


@pytest.mark.parametrize("guided", [False, True])
async def test_workflow_tool_recovers_a_missing_completion_event(
    workflow_tool_api, monkeypatch, guided
):
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )

    app, client, session, _, requests = workflow_tool_api
    original = app.state.connections.business.mutate
    failed = False
    guidance_sent = False
    original_authorize = FileToolMiddleware.authorize

    async def authorize(self, name, arguments):
        nonlocal guidance_sent
        if (
            guided
            and failed
            and not guidance_sent
            and name == "run_workflow"
            and self.configuration.workflow is None
        ):
            guidance_sent = True
            current = (await client.get(f"/api/v1/runs/{self.run.id}")).json()
            response = await client.post(
                f"/api/v1/runs/{self.run.id}/inputs",
                headers={
                    "Idempotency-Key": "recovery-guide",
                    "If-Match": f'"{current["version"]}"',
                },
                json={
                    "kind": "steer",
                    "expected_generation": current["generation"],
                    "input": {
                        "content_blocks": [{"type": "text", "text": "GUIDE DURING RECOVERY"}]
                    },
                },
            )
            assert response.status_code == 202, response.text
        return await original_authorize(self, name, arguments)

    monkeypatch.setattr(FileToolMiddleware, "authorize", authorize)

    async def unavailable(method, path, key, payload, handler, **kwargs):
        nonlocal failed
        if (
            path.endswith("/workflow-events")
            and payload.get("stage") == "complete"
            and payload.get("status") == "completed"
            and not failed
        ):
            failed = True
            raise RuntimeError("Simulated event write failure")
        return await original(method, path, key, payload, handler, **kwargs)

    monkeypatch.setattr(app.state.connections.business, "mutate", unavailable)
    accepted = (await create_turn(client, session["id"], "missing-event")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    await answer(client, run["id"], question["id"], "RECOVERED OUTPUT")
    stopped = await wait_status(client, run["id"], {"recovery_required", "failed", "succeeded"})
    assert stopped["status"] == "recovery_required", stopped
    finished = await advance(client, stopped)
    assert finished["status"] == "succeeded", finished
    assert finished["generation"] == stopped["generation"]
    if guided:
        assert "GUIDE DURING RECOVERY" in str(requests[-1]["messages"])
    progress = await events(app, run["id"])
    assert (
        len(
            [
                item
                for item in progress
                if item.payload["stage"] == "complete" and item.payload["status"] == "completed"
            ]
        )
        == 1
    ), {
        "events": [item.payload for item in progress],
        "invocations": (await client.get(f"/api/v1/runs/{run['id']}/invocations")).json(),
        "messages": requests[-1]["messages"],
    }
    assert failed
