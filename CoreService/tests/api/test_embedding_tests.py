"""Independent embedding endpoint probes reuse native embeddings and retain unknown usage."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_provider_tests import wait_job
from tests.integrations.test_models import binding
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def service(tmp_path, request):
    calls = []
    replies = []
    release = asyncio.Event()
    release.set()
    started = asyncio.Event()

    async def respond(request):
        calls.append(request)
        started.set()
        await release.wait()
        return replies.pop(0)

    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            definition = binding(
                getattr(request, "param", "anthropic_messages")
            ).provider.model_dump(mode="json")
            definition["model_profiles"] = []
            definition["embedding_profile"] = {
                "base_url": "https://embedding.example.test/v1",
                "model": "embed-model",
                "dimensions": 3,
            }
            response = await client.post(
                "/api/v1/providers",
                json={"definition": definition, "enabled": True, "write_scope": {"scope": "user"}},
                headers={"Idempotency-Key": "provider"},
            )
            assert response.status_code == 201, response.text
            assert_design_schema("Provider", response.json())
            yield app, client, response.json(), calls, replies, release, started


def embedding_response(vector=None, usage=True, index=0):
    body = {
        "model": "embed-model",
        "object": "list",
        "data": [
            {
                "object": "embedding",
                "index": index,
                "embedding": [0.1, 0.2, 0.3] if vector is None else vector,
            }
        ],
    }
    if usage:
        body["usage"] = {"prompt_tokens": 5, "total_tokens": 5}
    return httpx2.Response(200, json=body)


async def submit(client, provider, key="probe", **fields):
    return await client.post(
        f"/api/v1/providers/{provider['id']}/tests",
        json={"test_kind": "embedding", **fields},
        headers={"Idempotency-Key": key},
    )


@pytest.mark.parametrize(
    "service", ["openai_chat", "openai_responses", "anthropic_messages"], indirect=True
)
async def test_embedding_probe_uses_independent_native_endpoint_and_replays_once(service):
    _, client, provider, calls, replies, _, _ = service
    replies.append(embedding_response())
    response = await submit(client, provider)
    assert response.status_code == 202, response.text
    job = await wait_job(client, response.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["valid"] is True, job
    assert_design_schema("Job", job)
    assert job["result"]["usage"]["input_tokens"] == 5
    assert job["result"]["usage"]["total_tokens"] == 5
    assert job["result"]["usage"]["cost_amount"] is None
    assert len(calls) == 1
    assert str(calls[0].url) == "https://embedding.example.test/v1/embeddings"
    body = json.loads(calls[0].content)
    assert body == {
        "model": "embed-model",
        "input": ["ZeekAgent connection test."],
        "encoding_format": "float",
    }
    assert "Authorization" not in calls[0].headers
    assert calls[0].headers["Accept-Encoding"] == "identity"
    assert (await submit(client, provider)).json() == response.json()
    assert len(calls) == 1


async def test_requested_dimension_is_explicit_and_must_match_expected_width(service):
    _, client, provider, calls, replies, _, _ = service
    path = f"/api/v1/providers/{provider['id']}"
    definition = provider["definition"]
    definition["embedding_profile"]["request_dimensions"] = 2
    rejected = await client.patch(
        path, json={"definition": definition}, headers={"If-Match": '"1"'}
    )
    assert rejected.status_code == 422
    definition["embedding_profile"]["request_dimensions"] = 3
    updated = await client.patch(path, json={"definition": definition}, headers={"If-Match": '"1"'})
    assert updated.status_code == 200, updated.text
    replies.append(embedding_response())
    accepted = await submit(client, provider)
    result = await wait_job(client, accepted.json()["job_id"])
    assert result["result"]["valid"] is True
    assert json.loads(calls[0].content)["dimensions"] == 3


@pytest.mark.parametrize("vector,index", [([0.1], 0), ([0.1, True, 0.3], 0), ([0.1, 0.2, 0.3], 1)])
async def test_invalid_vectors_fail_probe_and_retain_reported_usage(service, vector, index):
    _, client, provider, calls, replies, _, _ = service
    replies.append(embedding_response(vector, index=index))
    response = await submit(client, provider)
    job = await wait_job(client, response.json()["job_id"])
    assert job["result"]["valid"] is False, job
    assert job["result"]["usage"]["total_tokens"] == 5
    assert len(calls) == 1


async def test_missing_embedding_usage_is_not_reported_as_zero(service):
    _, client, provider, _, replies, _, _ = service
    replies.append(embedding_response(usage=False))
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["result"]["valid"] is True, job
    assert job["result"]["usage"]["input_tokens"] is None
    assert job["result"]["usage"]["total_tokens"] is None


async def test_embedding_probe_cannot_select_chat_model(service):
    _, client, provider, calls, _, _, _ = service
    response = await submit(client, provider, model_ref="test/test-model")
    assert response.status_code == 422
    assert calls == []


async def test_disabled_embedding_target_is_rechecked_after_waiting_for_capacity(service):
    app, client, provider, calls, _, _, _ = service
    capacity = app.state.provider_tests.capacity
    for _ in range(app.state.settings.limits.concurrent_model_requests):
        await capacity.acquire()
    try:
        accepted = await submit(client, provider)
        await wait_job(client, accepted.json()["job_id"], {"running"})
        definition = provider["definition"]
        definition["embedding_profile"]["base_url"] = "https://changed.example/v1"
        updated = await client.patch(
            f"/api/v1/providers/{provider['id']}",
            json={"definition": definition},
            headers={"If-Match": '"1"'},
        )
        assert updated.status_code == 200
    finally:
        for _ in range(app.state.settings.limits.concurrent_model_requests):
            capacity.release()
    result = await wait_job(client, accepted.json()["job_id"])
    assert result["result"]["valid"] is False
    assert calls == []


async def test_embedding_response_limit_is_enforced(service):
    app, client, provider, calls, replies, _, _ = service
    replies.append(httpx2.Response(200, content=b" " * (app.state.settings.max_request_bytes + 1)))
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["result"]["valid"] is False
    assert len(calls) == 1


@pytest.mark.parametrize("status", [401, 500, 302])
async def test_embedding_failures_do_not_retry_or_follow_redirects(service, status):
    _, client, provider, calls, replies, _, _ = service
    replies.append(
        httpx2.Response(
            status,
            headers={"Location": "https://other.example/embeddings"},
            json={"error": {"message": "sensitive-provider-error"}},
        )
    )
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["result"]["valid"] is False
    assert "sensitive-provider-error" not in json.dumps(job)
    assert len(calls) == 1


async def test_embedding_uses_its_own_live_credential(service, monkeypatch):
    _, client, provider, calls, replies, _, _ = service
    monkeypatch.setenv("ZEEK_TEST_EMBED_KEY", "first-value")
    credential = (
        await client.post(
            "/api/v1/credentials",
            headers={"Idempotency-Key": "credential"},
            json={
                "source": "env",
                "kind": "provider_api_key",
                "write_scope": {"scope": "user"},
                "env_var": "ZEEK_TEST_EMBED_KEY",
            },
        )
    ).json()
    definition = provider["definition"]
    definition["embedding_profile"]["credential_ref"] = credential["id"]
    updated = await client.patch(
        f"/api/v1/providers/{provider['id']}",
        json={"definition": definition},
        headers={"If-Match": '"1"'},
    )
    assert updated.status_code == 200
    monkeypatch.setenv("ZEEK_TEST_EMBED_KEY", "current-value")
    replies.append(embedding_response())
    accepted = await submit(client, provider)
    job = await wait_job(client, accepted.json()["job_id"])
    assert job["result"]["valid"] is True
    assert calls[0].headers["Authorization"] == "Bearer current-value"
    assert "current-value" not in json.dumps(job)
