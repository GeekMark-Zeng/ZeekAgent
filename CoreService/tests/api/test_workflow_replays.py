"""Workflow checkpoint replay preserves completed prefixes and creates fresh decisions."""

from copy import deepcopy

import pytest

from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflow_debug import workflow_api as workflow_api
from tests.api.test_workflow_events import events
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_tool_lifecycle import answer
from tests.persistence.test_workflow_versions import approval_document as approval_document


@pytest.mark.parametrize("prefix", [False, True])
async def test_workflow_history_replay_uses_the_selected_checkpoint_and_new_answers(
    workflow_api, approval_document, prefix
):
    app, client = workflow_api
    if prefix:
        second = deepcopy(approval_document["nodes"]["approve"])
        second["prompt"] = "Second decision"
        second["input_schema"] = {
            "type": "object",
            "properties": {"topic": {"type": "string"}},
            "required": ["topic"],
        }
        second["bindings"] = {"topic": {"from": "/nodes/approve/output/text"}}
        approval_document["nodes"]["second"] = second
        approval_document["edges"] = [
            {"from": "approve", "to": "second"},
            {"from": "second", "to": "END"},
        ]
        approval_document["output_bindings"] = {"text": {"from": "/nodes/second/output/text"}}
    workflow, session, accepted = await start(client, approval_document)
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
    question = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"][0]
    if prefix:
        await answer(client, run["id"], question["id"], "KEEP FIRST RESULT")
        for _ in range(200):
            questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
            pending = [item for item in questions if item["status"] == "pending"]
            if pending and pending[0]["id"] != question["id"]:
                question = pending[0]
                break
            import asyncio

            await asyncio.sleep(0.01)
        else:
            pytest.fail("The second question was not published")
        run = await wait_status(client, run["id"], {"waiting_input", "failed"})
    reference = run["checkpoint_ref"]
    points = (await client.get(f"/api/v1/sessions/{session['id']}/checkpoints")).json()["items"]
    assert points and all(item["recoverable"] for item in points)
    selected = next(item for item in points if item["checkpoint_ref"] == reference)
    assert selected["position"] == "workflow"
    assert selected["recorded_nodes"] == (["approve"] if prefix else [])
    assert selected["recorded_node_count"] == (1 if prefix else 0)
    assert "KEEP FIRST RESULT" not in str(selected)
    await answer(client, run["id"], question["id"], "ORIGINAL RESULT")
    original = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert original["status"] == "succeeded", original
    path = f"/api/v1/runs/{run['id']}"
    body = {"expected_generation": original["generation"], "checkpoint_ref": reference}
    preview = await client.post(
        path + "/resume-previews",
        json=body,
        headers={"Idempotency-Key": "preview", "If-Match": f'"{original["version"]}"'},
    )
    assert preview.status_code == 201, preview.text
    replay = await client.post(
        path + "/resume",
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
    current = await wait_status(
        client,
        replay.json()["run_id"],
        {"waiting_input", "failed", "succeeded", "recovery_required"},
    )
    assert current["status"] == "waiting_input", current
    assert current["workflow_version_id"] == workflow["current_version_id"]
    assert current["origin_run_id"] == run["id"] and current["thread_id"] == original["thread_id"]
    questions = (await client.get(f"/api/v1/runs/{current['id']}/questions")).json()["items"]
    assert len(questions) == 1 and questions[0]["id"] != question["id"]
    if prefix:
        assert "Second decision" in questions[0]["prompt"]
        assert "KEEP FIRST RESULT" in questions[0]["prompt"]
    await answer(client, current["id"], questions[0]["id"], "REPLAYED RESULT")
    completed = await wait_status(
        client, current["id"], {"succeeded", "failed", "recovery_required"}
    )
    assert completed["status"] == "succeeded", completed
    assert (await client.get(path)).json() == original
    progress = await events(app, current["id"])
    assert {item.payload["node_id"] for item in progress} == {"second" if prefix else "approve"}
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    text = str([item["content_blocks"] for item in history if item["agent_name"] == "workflow"])
    assert "ORIGINAL RESULT" in text and "REPLAYED RESULT" in text
