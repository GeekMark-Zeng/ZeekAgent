"""Explicit job recovery never resends an unresolved or already successful Gist effect."""

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import seed_run
from tests.api.test_operations import evidence
from tests.api.test_shares import app as app
from tests.api.test_shares import client as client
from tests.api.test_shares import credential, preview, publish
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.web.internal.integrations.gists import GistClient


async def resume(client, job, key="resume", **body):
    return await client.post(
        f"/api/v1/jobs/{job.id}/resume",
        headers={"If-Match": f'"{job.version}"', "Idempotency-Key": key},
        json={"expected_version": job.version, **body},
    )


@pytest.mark.parametrize(
    "outcome,calls", [("confirmed_succeeded", 1), ("confirmed_not_executed", 2)]
)
async def test_recovery_requires_evidence_and_only_resends_confirmed_unexecuted_effect(
    app, client, monkeypatch, outcome, calls
):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    await publish(client, run.session_id, value, await credential(client, monkeypatch))
    requests = []
    receipt = {
        "kind": "share",
        "gist_id": "abc123",
        "gist_url": "https://gist.github.com/user/abc123",
        "visibility": "public",
    }

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ReadTimeout("uncertain", request=request)
        return httpx.Response(
            201, json={"id": receipt["gist_id"], "html_url": receipt["gist_url"], "public": True}
        )

    app.state.share_publisher.client = GistClient(8192, transport=httpx.MockTransport(handler))
    lease = await app.state.jobs.claim_next({"share"})
    with pytest.raises(ServiceError) as unknown:
        await app.state.share_publisher.execute(lease)
    assert unknown.value.code == ErrorCode.OPERATION_RESULT_UNKNOWN
    job = await app.state.jobs.finish(lease, "recovery_required")
    blocked = await resume(client, job)
    assert blocked.status_code == 409
    listed = await client.get(f"/api/v1/jobs/{job.id}/operations")
    assert_design_schema("OperationPage", listed.json())
    operation = listed.json()["items"][0]
    assert operation["status"] == "unknown"
    artifact = await evidence(client)
    resolved = await client.post(
        f"/api/v1/operations/{operation['id']}/resolutions",
        headers={"If-Match": f'"{operation["version"]}"', "Idempotency-Key": "resolve"},
        json={
            "expected_version": operation["version"],
            "action_digest": operation["action_digest"],
            "outcome": outcome,
            "result": receipt if outcome == "confirmed_succeeded" else None,
            "evidence_artifact_ids": [artifact["id"]],
            "note": "Verified remote Gist state.",
        },
    )
    assert resolved.status_code == 200, resolved.text
    assert (await app.state.jobs.get(job.id)).status == "recovery_required"
    resumed = await resume(client, job)
    assert resumed.status_code == 202, resumed.text
    assert (await resume(client, job)).json() == resumed.json()
    assert (await resume(client, job, key="stale")).status_code == 412
    retried = await app.state.jobs.claim_next({"share"})
    result = await app.state.share_publisher.execute(retried)
    assert result.model_dump(mode="json") == receipt
    assert len(requests) == calls
    assert (await app.state.jobs.finish(retried, "succeeded", result=result)).status == "succeeded"


async def test_resume_rejects_active_jobs_and_disagreeing_resource_versions(app, client):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    accepted = await publish(client, run.session_id, value)
    job = await app.state.jobs.get(accepted.json()["job_id"])
    assert (await resume(client, job)).status_code == 409
    assert (await resume(client, job, expected_version=job.version + 1)).status_code == 422
    assert (await client.get("/api/v1/jobs/missing/operations")).status_code == 404
