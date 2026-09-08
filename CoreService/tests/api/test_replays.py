"""Explicit preview digests gate native historical replay HTTP admission."""

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service


async def test_replay_http_requires_matching_preview_and_preserves_original(running_service):
    app, client, probe, session = running_service
    accepted = await create_turn(client, session, "source")
    original = await wait_status(client, accepted.json()["run_id"], {"succeeded"})
    points = (await client.get(f"/api/v1/sessions/{session}/checkpoints")).json()["items"]
    point = next(item for item in points if item["superstep"] == 1)
    body = {
        "expected_generation": original["generation"],
        "checkpoint_ref": point["checkpoint_ref"],
    }
    path = f"/api/v1/runs/{original['id']}"
    preview_headers = {"Idempotency-Key": "preview", "If-Match": f'"{original["version"]}"'}
    response = await client.post(path + "/resume-previews", json=body, headers=preview_headers)
    assert response.status_code == 201, response.text
    preview = response.json()
    assert_design_schema("ResumePreview", preview)
    assert (
        await client.post(path + "/resume-previews", json=body, headers=preview_headers)
    ).json() == preview
    resume = {
        **body,
        "expected_version": original["version"],
        "action": "replay",
        "preview_id": preview["id"],
        "impact_digest": "sha256:" + "0" * 64,
    }
    headers = {"Idempotency-Key": "wrong", "If-Match": f'"{original["version"]}"'}
    assert (await client.post(path + "/resume", json=resume, headers=headers)).status_code == 409
    resume["impact_digest"] = preview["impact_digest"]
    headers["Idempotency-Key"] = "replay"
    response = await client.post(path + "/resume", json=resume, headers=headers)
    assert response.status_code == 202, response.text
    result = await wait_status(
        client, response.json()["run_id"], {"succeeded", "failed", "recovery_required"}
    )
    assert result["status"] == "succeeded"
    assert result["thread_id"] == original["thread_id"]
    assert result["origin_run_id"] == original["id"]
    assert (await client.get(path)).json() == original
    assert (
        await client.post(path + "/resume", json=resume, headers=headers)
    ).json() == response.json()
