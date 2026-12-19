"""Repeated historical branches must execute their remaining models again."""

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service


async def test_replaying_a_replayed_run_executes_a_new_model_request(running_service):
    _, client, probe, session = running_service
    accepted = await create_turn(client, session, "source")
    source = await wait_status(client, accepted.json()["run_id"], {"succeeded"})
    for index in range(2):
        points = (await client.get(f"/api/v1/sessions/{session}/checkpoints")).json()["items"]
        selected = [item for item in points if item["source_run_id"] == source["id"]]
        point = (
            next(item for item in selected if item["superstep"] == 1)
            if index == 0
            else min(selected, key=lambda item: item["superstep"])
        )
        path = f"/api/v1/runs/{source['id']}"
        body = {
            "expected_generation": source["generation"],
            "checkpoint_ref": point["checkpoint_ref"],
        }
        headers = {"Idempotency-Key": "preview-" + str(index), "If-Match": f'"{source["version"]}"'}
        preview = await client.post(path + "/resume-previews", json=body, headers=headers)
        assert preview.status_code == 201, preview.text
        headers["Idempotency-Key"] = "replay-" + str(index)
        replay = await client.post(
            path + "/resume",
            json={
                **body,
                "expected_version": source["version"],
                "action": "replay",
                "preview_id": preview.json()["id"],
                "impact_digest": preview.json()["impact_digest"],
            },
            headers=headers,
        )
        assert replay.status_code == 202, replay.text
        current = await wait_status(
            client, replay.json()["run_id"], {"succeeded", "failed", "recovery_required"}
        )
        assert current["status"] == "succeeded", current
        assert (await client.get(path)).json() == source
        assert len(probe.requests) == index + 2
        source = current
