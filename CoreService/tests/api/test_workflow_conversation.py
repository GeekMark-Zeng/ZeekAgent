"""Root workflow results remain first-class main conversation evidence."""

from tests.api.test_run_execution import (
    create_turn,
    wait_status,
)
from tests.api.test_run_execution import (
    running_service as running_service,
)
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_drafting import wait_job
from tests.api.test_workflow_runs import start
from tests.persistence.test_workflow_versions import approval_document as approval_document


async def test_root_workflow_result_is_sent_to_next_model_and_can_be_pinned(
    running_service, approval_document
):
    _, client, probe, _ = running_service
    _, session, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    answered = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "answer", "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "answer",
            "expected_generation": run["generation"],
            "question_id": question["id"],
            "input": {
                "content_blocks": [
                    {"type": "text", "text": '{"approved":true,"text":"ROOT WORKFLOW EVIDENCE"}'}
                ]
            },
        },
    )
    assert answered.status_code == 202, answered.text
    assert (await wait_status(client, run["id"], {"succeeded", "failed"}))["status"] == "succeeded"
    next_turn = (
        await create_turn(client, session["id"], "continue", "Use the preceding workflow result.")
    ).json()
    assert (await wait_status(client, next_turn["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    assert any(
        message["role"] == "assistant" and "ROOT WORKFLOW EVIDENCE" in str(message["content"])
        for message in probe.requests[-1]["messages"]
    )
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    result = next(message for message in history if message["agent_name"] == "workflow")
    pins = await client.get(f"/api/v1/sessions/{session['id']}/context/pins")
    changed = await client.put(
        f"/api/v1/sessions/{session['id']}/context/pins",
        headers={"Idempotency-Key": "pin-result", "If-Match": pins.headers["ETag"]},
        json={"message_ids": [result["id"]]},
    )
    assert changed.status_code == 200, changed.text
    assert result["id"] in changed.json()["message_ids"]
    exported = await client.post(
        f"/api/v1/sessions/{session['id']}/exports",
        headers={"Idempotency-Key": "export-root"},
        json={"format": "json"},
    )
    assert exported.status_code == 202, exported.text
    job = await wait_job(client, exported.json()["job_id"])
    assert job["status"] == "succeeded", job
    content = (await client.get(f"/api/v1/artifacts/{job['result']['artifact_id']}/content")).json()
    assert result["id"] in {message["id"] for message in content["messages"]}
    assert content["subagent_summaries"] == []
