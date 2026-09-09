"""An applied manual summary changes the next compatible model input of the same run."""

import json

import pytest

from tests.api.test_manual_compression import compression as compression
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.runtime.test_file_tools import tool_stream


@pytest.mark.parametrize("scenario", ["apply", "pin", "unavailable"])
async def test_active_run_adopts_manual_summary_at_next_model_boundary(
    compression, scenario, monkeypatch
):
    pin_after_apply = scenario == "pin"
    _, client, probe, session, _, _, url, _, _ = compression
    probe.outputs.append(
        tool_stream([("ask_user", {"prompt": "Continue?", "options": ["Continue"]})])
    )
    accepted = (await create_turn(client, session, "active", text="CURRENT_REQUIREMENT")).json()
    run = await wait_status(client, accepted["run_id"], {"waiting_input", "failed", "succeeded"})
    assert run["status"] == "waiting_input", run
    before = (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"]
    observed = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    headers = {"If-Match": f'"{observed["version"]}"', "Idempotency-Key": "active-preview"}
    body = {"action": "preview", "expected_context_version": observed["version"]}
    response = await client.post(url, json=body, headers=headers)
    assert response.status_code == 200, response.text
    preview = response.json()["preview"]
    response = await client.post(
        url,
        json={**body, "action": "apply", "preview_id": preview["id"]},
        headers={**headers, "Idempotency-Key": "active-apply"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["effective_at"] == "next_model_call"
    assert (await client.get(f"/api/v1/sessions/{session}/context")).json() == observed
    assert (await client.get(f"/api/v1/sessions/{session}/messages")).json()["items"] == before
    if scenario == "unavailable":

        async def unavailable(*args):
            raise OSError("The summary artifact is unavailable")

        monkeypatch.setattr("zeekagent.runtime.live_compression.load_summary", unavailable)
    if pin_after_apply:
        path = f"/api/v1/sessions/{session}/context/pins"
        pins = await client.get(path)
        updated = await client.put(
            path,
            json={"message_ids": [before[0]["id"]]},
            headers={"If-Match": pins.headers["ETag"], "Idempotency-Key": "protect-source"},
        )
        assert updated.status_code == 200, updated.text
    questions = (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"]
    current = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    answer = await client.post(
        f"/api/v1/runs/{run['id']}/inputs",
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "continue"},
        json={
            "kind": "answer",
            "expected_generation": current["generation"],
            "question_id": questions[0]["id"],
            "input": {"content_blocks": [{"type": "text", "text": "Continue"}]},
        },
    )
    assert answer.status_code == 202, answer.text
    final = await wait_status(
        client, run["id"], {"succeeded", "failed", "paused", "recovery_required"}
    )
    assert final["status"] == "succeeded", final
    actual = json.dumps(probe.requests[-1])
    assert "CURRENT_REQUIREMENT" in actual
    assert ("ORIGINAL_REQUIREMENT" in actual) is (scenario != "apply")
    assert ("Retained original decision" in actual) is (scenario == "apply")
    context = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    codes = {item["code"] for item in context["diagnostics"]}
    assert ("context_manual_summary_applied" in codes) is (scenario == "apply")
    assert ("manual_summary_unavailable" in codes) is (scenario == "unavailable")
