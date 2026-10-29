"""Invalid reconciliation receipts must not consume the only recovery opportunity."""

import httpx
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_events import seed_run
from tests.api.test_job_resume import resume
from tests.api.test_operations import evidence
from tests.api.test_shares import app as app
from tests.api.test_shares import client as client
from tests.api.test_shares import credential, preview, publish
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.web.internal.integrations.gists import GistClient

RECEIPT = {
    "kind": "share",
    "gist_id": "abc123",
    "gist_url": "https://gist.github.com/user/abc123",
    "visibility": "public",
}


@pytest.fixture
async def uncertain_share(app, client, monkeypatch):
    run = await seed_run(app)
    frozen = (await preview(client, run.session_id)).json()
    await publish(client, run.session_id, frozen, await credential(client, monkeypatch))
    requests = []

    def uncertain(request):
        requests.append(request)
        raise httpx.ReadTimeout("The response was lost.", request=request)

    app.state.share_publisher.client = GistClient(8192, transport=httpx.MockTransport(uncertain))
    lease = await app.state.jobs.claim_next({"share"})
    with pytest.raises(ServiceError, match="outcome is unknown"):
        await app.state.share_publisher.execute(lease)
    job = await app.state.jobs.finish(lease, "recovery_required")
    operation = (await client.get(f"/api/v1/jobs/{job.id}/operations")).json()["items"][0]
    artifact = await evidence(client)
    return job, operation, artifact, requests


async def resolve_receipt(client, operation, artifact, receipt, key="resolve"):
    return await client.post(
        f"/api/v1/operations/{operation['id']}/resolutions",
        headers={"If-Match": f'"{operation["version"]}"', "Idempotency-Key": key},
        json={
            "expected_version": operation["version"],
            "action_digest": operation["action_digest"],
            "outcome": "confirmed_succeeded",
            "result": receipt,
            "evidence_artifact_ids": [artifact["id"]],
            "note": "Checked the remote result against the frozen request.",
        },
    )


@pytest.mark.parametrize(
    "receipt",
    [
        None,
        {},
        {**RECEIPT, "gist_url": "https://example.invalid/abc123"},
        {**RECEIPT, "visibility": "secret"},
    ],
    ids=["missing", "incomplete", "wrong-url", "wrong-visibility"],
)
async def test_invalid_gist_receipt_keeps_operation_unknown_and_can_be_corrected(
    app, client, uncertain_share, receipt
):
    job, operation, artifact, requests = uncertain_share
    rejected = await resolve_receipt(client, operation, artifact, receipt)
    assert rejected.status_code == 422, rejected.text
    assert_design_schema("ErrorResponse", rejected.json())
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    assert (await resume(client, job)).status_code == 409
    accepted = await resolve_receipt(client, operation, artifact, RECEIPT)
    assert accepted.status_code == 200, accepted.text
    assert (await resolve_receipt(client, operation, artifact, RECEIPT)).json() == accepted.json()
    assert (await resume(client, job)).status_code == 202
    lease = await app.state.jobs.claim_next({"share"})
    result = await app.state.share_publisher.execute(lease)
    assert result.model_dump(mode="json") == RECEIPT
    assert (await app.state.jobs.finish(lease, "succeeded", result=result)).status == "succeeded"
    assert len(requests) == 1
