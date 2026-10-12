"""Turn preparation ignores title updates while preserving configuration conflicts."""

import pytest

from tests.api.test_run_execution import wait_status
from tests.api.test_session_starts import body, counts, wait_job
from tests.api.test_session_starts import start_service as start_service


async def test_title_job_finishing_during_followup_preparation_does_not_reject_or_duplicate_turn(
    start_service, monkeypatch
):
    app, client, controls, *_ = start_service
    controls["release"].clear()
    first = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "first"}
    )
    assert first.status_code == 201, first.text
    started = first.json()
    completed = await wait_status(client, started["run"]["run_id"], {"succeeded", "failed"})
    assert completed["status"] == "succeeded"
    original = app.state.runs.prepare_configuration

    async def prepare(session, request):
        configuration = await original(session, request)
        controls["release"].set()
        job = await wait_job(client, started["title_job_id"])
        assert job["result"]["applied"] is True
        return configuration

    monkeypatch.setattr(app.state.runs, "prepare_configuration", prepare)
    path = f"/api/v1/sessions/{started['session']['id']}/turns"
    request = {"input": body()["input"], "development_action": "new", "busy_action": "reject"}
    headers = {"Idempotency-Key": "followup"}
    accepted = await client.post(path, json=request, headers=headers)
    assert accepted.status_code == 202, accepted.text
    followup = await wait_status(client, accepted.json()["run_id"], {"succeeded", "failed"})
    assert followup["status"] == "succeeded", followup
    repeated = await client.post(path, json=request, headers=headers)
    assert repeated.status_code == 202
    assert repeated.json() == accepted.json()
    current = (await client.get(f"/api/v1/sessions/{started['session']['id']}")).json()
    assert current["title"] == controls["title"]
    assert await counts(app) == [1, 2, 4, 2]


@pytest.mark.parametrize(
    "patch",
    [
        {"mode": "plan"},
        {"model_ref": "test/test-model"},
        {"reasoning_effort": "low"},
        {"permission_level": "workspace_readonly"},
    ],
)
async def test_changed_execution_defaults_still_reject_prepared_turn(
    start_service, monkeypatch, patch
):
    app, client, _, *_ = start_service
    first = await client.post(
        "/api/v1/sessions", json=body(), headers={"Idempotency-Key": "first"}
    )
    assert first.status_code == 201, first.text
    started = first.json()
    await wait_status(client, started["run"]["run_id"], {"succeeded", "failed"})
    await wait_job(client, started["title_job_id"])
    original = app.state.runs.prepare_configuration
    session_path = f"/api/v1/sessions/{started['session']['id']}"

    async def prepare(session, request):
        configuration = await original(session, request)
        current = await client.get(session_path)
        changed = await client.patch(
            session_path, json=patch, headers={"If-Match": current.headers["etag"]}
        )
        assert changed.status_code == 200, changed.text
        return configuration

    monkeypatch.setattr(app.state.runs, "prepare_configuration", prepare)
    rejected = await client.post(
        session_path + "/turns",
        json={"input": body()["input"], "development_action": "new"},
        headers={"Idempotency-Key": "followup"},
    )
    assert rejected.status_code == 409, rejected.text
    assert "Session defaults changed" in rejected.text
    assert await counts(app) == [1, 1, 2, 1]


@pytest.mark.parametrize("change", ["workspace_root", "context_epoch"])
async def test_changed_execution_boundary_rejects_prepared_turn(
    start_service, monkeypatch, tmp_path, change
):
    app, client, _, *_ = start_service
    fields = {"mode": "plan"}
    if change == "workspace_root":
        root = tmp_path / "project"
        root.mkdir()
        workspace = await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(root)},
            headers={"Idempotency-Key": "workspace"},
        )
        assert workspace.status_code == 201, workspace.text
        fields["workspace_id"] = workspace.json()["id"]
    first = await client.post(
        "/api/v1/sessions", json=body(**fields), headers={"Idempotency-Key": "first"}
    )
    assert first.status_code == 201, first.text
    started = first.json()
    completed = await wait_status(client, started["run"]["run_id"], {"succeeded", "failed"})
    assert completed["status"] == "succeeded", completed
    await wait_job(client, started["title_job_id"])
    original = app.state.runs.prepare_configuration
    session_path = f"/api/v1/sessions/{started['session']['id']}"

    async def prepare(session, request):
        configuration = await original(session, request)
        if change == "workspace_root":
            target = tmp_path / "replacement"
            target.mkdir()
            path = f"/api/v1/workspaces/{fields['workspace_id']}"
            current = await client.get(path)
            changed = await client.post(
                path + "/reassociate",
                json={"root_path": str(target)},
                headers={"If-Match": current.headers["etag"], "Idempotency-Key": "reassociate"},
            )
        else:
            context = (await client.get(session_path + "/context")).json()
            changed = await client.post(
                session_path + "/context/clear",
                json={"expected_context_version": context["version"]},
                headers={"If-Match": f'"{context["version"]}"', "Idempotency-Key": "clear"},
            )
        assert changed.status_code == 200, changed.text
        return configuration

    monkeypatch.setattr(app.state.runs, "prepare_configuration", prepare)
    rejected = await client.post(
        session_path + "/turns",
        json={"input": body()["input"], "development_action": "new"},
        headers={"Idempotency-Key": "followup"},
    )
    assert rejected.status_code == 409, rejected.text
    assert "Session defaults changed" in rejected.text
    assert await counts(app) == [1, 1, 2, 1]
