"""Guidance preserves saved workflow questions and checkpoint continuation."""

from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.persistence.test_workflow_versions import approval_document as approval_document


async def test_guidance_does_not_supersede_workflow_question_on_answered_continuation(
    workflow_api,
    approval_document,
):
    _, client = workflow_api
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    assert run["status"] == "waiting_input", run
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    guided = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "guidance", "If-Match": f'"{run["version"]}"'},
        json={
            "kind": "steer",
            "expected_generation": run["generation"],
            "input": {"content_blocks": [{"type": "text", "text": "Keep the approved value."}]},
        },
    )
    assert guided.status_code == 202, guided.text
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert current["generation"] == run["generation"]
    assert (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0][
        "status"
    ] == "pending"
    answer = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"Idempotency-Key": "answer", "If-Match": f'"{current["version"]}"'},
        json={
            "kind": "answer",
            "expected_generation": current["generation"],
            "question_id": question["id"],
            "input": {
                "content_blocks": [{"type": "text", "text": '{"approved":true,"text":"retained"}'}]
            },
        },
    )
    assert answer.status_code == 202, answer.text
    completed = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert completed["status"] == "succeeded", completed
    assert completed["generation"] == run["generation"]
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    assert [(item["id"], item["status"]) for item in questions] == [(question["id"], "answered")]
    inputs = (await client.get(f"/api/v1/runs/{run['id']}/inputs")).json()["items"]
    assert len(inputs) == 2
    assert all(item["status"] == "applied" for item in inputs)
