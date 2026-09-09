"""Historical workflow guidance is frozen at the checkpoint and audited in new model calls."""

from copy import deepcopy

from tests.api.test_run_execution import wait_status
from tests.api.test_run_workflow_tool import workflow_tool_api as workflow_tool_api
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_tool_lifecycle import answer
from tests.persistence.test_workflow_versions import approval_document as approval_document


async def guide(client, run_id, text):
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    result = await client.post(
        f"/api/v1/runs/{run_id}/inputs",
        json={
            "kind": "steer",
            "expected_generation": run["generation"],
            "input": {"content_blocks": [{"type": "text", "text": text}]},
        },
        headers={"Idempotency-Key": text, "If-Match": f'"{run["version"]}"'},
    )
    assert result.status_code == 202, result.text


async def pending_question(client, run_id, previous=None):
    import asyncio

    for _ in range(500):
        run = (await client.get(f"/api/v1/runs/{run_id}")).json()
        values = (await client.get(f"/api/v1/runs/{run_id}/questions")).json()["items"]
        pending = [
            item for item in values if item["status"] == "pending" and item["id"] != previous
        ]
        if run["status"] == "waiting_input" and pending:
            return run, pending[0]
        assert run["status"] not in {"failed", "recovery_required", "succeeded"}, run
        await asyncio.sleep(0.01)
    raise AssertionError("Workflow question did not become ready")


async def test_replay_applies_only_guidance_before_the_selected_checkpoint(
    workflow_tool_api, approval_document
):
    app, client, session, workflow, requests = workflow_tool_api
    inputs = {"type": "object", "properties": {"topic": {"type": "string"}}, "required": ["topic"]}
    outputs = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    second = deepcopy(approval_document["nodes"]["approve"])
    second.update(
        prompt="Second checkpoint",
        input_schema=inputs,
        bindings={"topic": {"from": "/nodes/approve/output/text"}},
    )
    approval_document["nodes"].update(
        second=second,
        generate={
            "type": "agent",
            "agent_ref": "builtin:code-reviewer",
            "model_ref": None,
            "input_schema": inputs,
            "output_schema": outputs,
            "tools": [],
            "prompt": "Return an answer.",
            "bindings": {"topic": {"from": "/nodes/second/output/text"}},
        },
    )
    approval_document["edges"] = [
        {"from": "approve", "to": "second"},
        {"from": "second", "to": "generate"},
        {"from": "generate", "to": "END"},
    ]
    approval_document["output_bindings"] = {"text": {"from": "/nodes/generate/output/text"}}
    version = await client.post(
        f"/api/v1/workflows/{workflow['id']}/versions",
        json={"source": {"format": "json", "document": approval_document}},
        headers={"Idempotency-Key": "guided-version", "If-Match": f'"{workflow["version"]}"'},
    )
    assert version.status_code == 201, version.text
    accepted = await client.post(
        f"/api/v1/workflows/{workflow['id']}/runs",
        json={
            "version_id": version.json()["id"],
            "session_id": session["id"],
            "input": {"topic": "topic"},
        },
        headers={"Idempotency-Key": "original"},
    )
    assert accepted.status_code == 202, accepted.text
    run_id = accepted.json()["run_id"]
    _, first = await pending_question(client, run_id)
    await guide(client, run_id, "GUIDANCE BEFORE CHECKPOINT")
    await answer(client, run_id, first["id"], "FIRST RESULT")
    boundary, second = await pending_question(client, run_id, first["id"])
    await guide(client, run_id, "GUIDANCE AFTER CHECKPOINT")
    await answer(client, run_id, second["id"], "SECOND RESULT")
    original = await wait_status(client, run_id, {"succeeded", "failed", "recovery_required"})
    assert original["status"] == "succeeded", original
    assert "GUIDANCE AFTER CHECKPOINT" in str(requests[-1]["messages"])
    before_count = len(requests)
    body = {
        "expected_generation": original["generation"],
        "checkpoint_ref": boundary["checkpoint_ref"],
    }
    preview = await client.post(
        f"/api/v1/runs/{run_id}/resume-previews",
        json=body,
        headers={"Idempotency-Key": "preview", "If-Match": f'"{original["version"]}"'},
    )
    assert preview.status_code == 201, preview.text
    replay = await client.post(
        f"/api/v1/runs/{run_id}/resume",
        json={
            **body,
            "expected_version": original["version"],
            "action": "replay",
            "preview_id": preview.json()["id"],
            "impact_digest": preview.json()["impact_digest"],
        },
        headers={"Idempotency-Key": "replay", "If-Match": f'"{original["version"]}"'},
    )
    assert replay.status_code == 202, replay.text
    new_id = replay.json()["run_id"]
    replay_boundary, question = await pending_question(client, new_id)
    assert "Second checkpoint" in question["prompt"]
    await answer(client, new_id, question["id"], "REPLAYED SECOND RESULT")
    finished = await wait_status(client, new_id, {"succeeded", "failed", "recovery_required"})
    assert finished["status"] == "succeeded", finished
    assert len(requests) == before_count + 1
    actual = str(requests[-1]["messages"])
    assert "GUIDANCE BEFORE CHECKPOINT" in actual
    assert "GUIDANCE AFTER CHECKPOINT" not in actual
    invocations = (await client.get(f"/api/v1/runs/{new_id}/invocations")).json()["items"]
    child = next(item for item in invocations if item["kind"] == "subagent")
    context = await client.get(f"/api/v1/invocations/{child['id']}/context")
    assert context.status_code == 200, context.text
    assert boundary["checkpoint_ref"]["checkpoint_id"] in context.text
    body = {
        "expected_generation": finished["generation"],
        "checkpoint_ref": replay_boundary["checkpoint_ref"],
    }
    preview = await client.post(
        f"/api/v1/runs/{new_id}/resume-previews",
        json=body,
        headers={"Idempotency-Key": "preview-again", "If-Match": f'"{finished["version"]}"'},
    )
    assert preview.status_code == 201, preview.text
    replay = await client.post(
        f"/api/v1/runs/{new_id}/resume",
        json={
            **body,
            "expected_version": finished["version"],
            "action": "replay",
            "preview_id": preview.json()["id"],
            "impact_digest": preview.json()["impact_digest"],
        },
        headers={"Idempotency-Key": "replay-again", "If-Match": f'"{finished["version"]}"'},
    )
    assert replay.status_code == 202, replay.text
    repeated_id = replay.json()["run_id"]
    _, question = await pending_question(client, repeated_id)
    await answer(client, repeated_id, question["id"], "REPEATED RESULT")
    repeated = await wait_status(client, repeated_id, {"succeeded", "failed", "recovery_required"})
    assert repeated["status"] == "succeeded", repeated
    actual = str(requests[-1]["messages"])
    assert "GUIDANCE BEFORE CHECKPOINT" in actual
    assert "GUIDANCE AFTER CHECKPOINT" not in actual
