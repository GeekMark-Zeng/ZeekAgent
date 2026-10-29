"""Publication previews bind immutable content, visibility, and one journaled network effect."""

import asyncio
import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_events import seed_run
from tests.api.test_exports import message
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.modules.capabilities.web.internal.integrations.gists import GistClient
from zeekagent.modules.service.internal.runtime.job_dispatcher import JobDispatcher, JobHandler
from zeekagent.modules.storage.internal.persistence.operation_tables import operations


async def preview(client, session_id, key="preview", **kwargs):
    return await client.post(
        f"/api/v1/sessions/{session_id}/share-previews",
        headers={"Idempotency-Key": key},
        json={"options": {"format": "markdown", **kwargs}},
    )


async def credential(client, monkeypatch):
    monkeypatch.setenv("ZEEK_GIST_TEST_TOKEN", "private-gist-test-token")
    response = await client.post(
        "/api/v1/credentials",
        headers={"Idempotency-Key": "github"},
        json={
            "source": "env",
            "kind": "github_token",
            "write_scope": {"scope": "user"},
            "env_var": "ZEEK_GIST_TEST_TOKEN",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


async def publish(client, session_id, value, credential_ref="missing", key="publish", **overrides):
    return await client.post(
        f"/api/v1/sessions/{session_id}/shares",
        headers={"Idempotency-Key": key},
        json={
            "preview_id": value["preview_id"],
            "content_digest": value["content_digest"],
            "credential_ref": credential_ref,
            "visibility": value["visibility"],
            **overrides,
        },
    )


async def test_preview_is_local_frozen_and_contains_readable_exact_files(app, client):
    run = await seed_run(app)
    await message(app, run.session_id, "Approved content.")
    response = await preview(client, run.session_id)
    assert response.status_code == 201, response.text
    assert_design_schema("SharePreview", response.json())
    assert response.json()["visibility"] == "public"
    await message(app, run.session_id, "Later content.")
    assert (await preview(client, run.session_id)).json() == response.json()
    content = response.json()["files"][0]["content"]
    assert "Approved content." in content and "Later content." not in content
    assert await app.state.jobs.claim_next({"share"}) is None


async def test_gist_text_artifacts_are_included_while_images_and_binary_are_explicitly_excluded(
    app, client
):
    run = await seed_run(app)
    image = (await upload(client)).json()
    text = (await upload(client, data=b"Readable", media="text/plain", key="text")).json()
    binary = (
        await upload(
            client,
            data=b"\x00\xff",
            media="application/octet-stream",
            key="binary",
            purpose="evidence",
        )
    ).json()
    from zeekagent.domain.resources import ContentBlock
    from zeekagent.modules.storage.internal.application.history import HistoryService

    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction,
            run.session_id,
            "assistant",
            [
                ContentBlock(type="artifact", artifact_id=item["id"])
                for item in [image, text, binary]
            ],
        )
    response = await preview(client, run.session_id, include_images=True, include_artifacts=True)
    assert response.status_code == 201, response.text
    assert set(response.json()["excluded_artifact_ids"]) == {image["id"], binary["id"]}
    assert [file["content"] for file in response.json()["files"][1:]] == ["Readable"]


@pytest.mark.parametrize(
    "change", [{"visibility": "secret"}, {"content_digest": "sha256:" + "0" * 64}]
)
async def test_publication_rejects_changed_digest_or_visibility(app, client, change):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    assert (await publish(client, run.session_id, value, **change)).status_code == 409
    assert await app.state.jobs.claim_next({"share"}) is None


async def test_expired_preview_cannot_create_new_job_but_accepted_publication_is_stable(
    app, client, monkeypatch
):
    run = await seed_run(app)
    first = (await preview(client, run.session_id)).json()
    second = (await preview(client, run.session_id, key="second")).json()
    accepted = await publish(client, run.session_id, first)
    assert accepted.status_code == 202
    later = utc_now() + timedelta(hours=1)
    monkeypatch.setattr(
        "zeekagent.modules.service.internal.application.share_previews.utc_now", lambda: later
    )
    duplicate = await publish(client, run.session_id, first, key="duplicate")
    assert duplicate.json() == accepted.json()
    assert (await publish(client, run.session_id, second, key="expired")).status_code == 410


async def test_concurrent_publication_requests_share_one_job(app, client):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    responses = await asyncio.gather(
        *(publish(client, run.session_id, value, key=f"click-{index}") for index in range(4))
    )
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["job_id"] for response in responses}) == 1
    assert (
        await publish(client, run.session_id, value, credential_ref="different", key="different")
    ).status_code == 409


async def test_gist_sends_exact_preview_once_and_does_not_persist_token(app, client, monkeypatch):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    token_id = await credential(client, monkeypatch)
    await publish(client, run.session_id, value, token_id)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            201,
            json={
                "id": "abc123",
                "html_url": "https://gist.github.com/user/abc123",
                "public": True,
            },
        )

    app.state.share_publisher.client = GistClient(8192, transport=httpx.MockTransport(handler))
    lease = await app.state.jobs.claim_next({"share"})
    result = await app.state.share_publisher.execute(lease)
    assert await app.state.share_publisher.execute(lease) == result
    job = await app.state.jobs.finish(lease, "succeeded", result=result)
    assert_design_schema("ShareJobResult", result.model_dump(mode="json"))
    assert_design_schema("Job", job.model_dump(mode="json"))
    assert len(requests) == 1
    sent = requests[0]
    assert str(sent.url) == "https://api.github.com/gists"
    assert sent.headers["Authorization"] == "Bearer private-gist-test-token"
    body = json.loads(sent.content)
    assert body["public"] is True
    assert body["files"] == {file["name"]: {"content": file["content"]} for file in value["files"]}
    async with app.state.connections.business.engine.connect() as connection:
        records = list((await connection.execute(select(operations.c.snapshot_json))).scalars())
    assert "private-gist-test-token" not in json.dumps(records)


@pytest.mark.parametrize("failure", ["timeout", "server", "redirect", "receipt", "oversize"])
async def test_uncertain_publication_marks_operation_unknown_and_job_requires_reconciliation(
    app, client, monkeypatch, failure
):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    token_id = await credential(client, monkeypatch)
    accepted = await publish(client, run.session_id, value, token_id)
    requests = []

    def handler(request):
        requests.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if failure == "server":
            return httpx.Response(500)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://untrusted.invalid/"})
        if failure == "oversize":
            return httpx.Response(201, content=b"x" * 9000)
        return httpx.Response(
            201, json={"id": "other", "html_url": "https://untrusted.invalid/other", "public": True}
        )

    app.state.share_publisher.client = GistClient(8192, transport=httpx.MockTransport(handler))
    dispatcher = JobDispatcher(
        app.state.jobs, {"share": JobHandler(app.state.share_publisher.execute)}
    )
    await dispatcher.start()
    try:
        async with asyncio.timeout(5):
            while True:
                job = await app.state.jobs.get(accepted.json()["job_id"])
                if job.status == "recovery_required":
                    break
                await asyncio.sleep(0.01)
        identifier = job.diagnostics[0].details["operation_id"]
        assert (await app.state.operations.get(identifier)).status == "unknown"
        assert len(requests) == 1
    finally:
        await dispatcher.stop()
    assert await app.state.jobs.claim_next({"share"}) is None


async def test_definite_github_rejection_is_failed_without_an_unknown_effect(
    app, client, monkeypatch
):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    await publish(client, run.session_id, value, await credential(client, monkeypatch))
    app.state.share_publisher.client = GistClient(
        8192, transport=httpx.MockTransport(lambda request: httpx.Response(403))
    )
    lease = await app.state.jobs.claim_next({"share"})
    with pytest.raises(ServiceError) as error:
        await app.state.share_publisher.execute(lease)
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    async with app.state.connections.business.engine.connect() as connection:
        status = await connection.scalar(select(operations.c.status))
    assert status == "failed"


async def test_revoked_credential_is_checked_before_network_dispatch(app, client, monkeypatch):
    run = await seed_run(app)
    value = (await preview(client, run.session_id)).json()
    token_id = await credential(client, monkeypatch)
    await publish(client, run.session_id, value, token_id)
    await client.delete(f"/api/v1/credentials/{token_id}", headers={"If-Match": '"1"'})
    requests = []
    app.state.share_publisher.client = GistClient(
        8192, transport=httpx.MockTransport(lambda request: requests.append(request))
    )
    lease = await app.state.jobs.claim_next({"share"})
    with pytest.raises(ServiceError):
        await app.state.share_publisher.execute(lease)
    assert requests == []


@pytest.mark.parametrize("limit", ["gist_file_bytes", "gist_total_bytes"])
async def test_preview_limits_fail_without_truncating_the_document(app, client, limit):
    run = await seed_run(app)
    setattr(app.state.share_previews.settings, limit, 1)
    response = await preview(client, run.session_id)
    assert response.status_code == 413
